"""UI-agnostic desktop controller coordinating setup, licensing, worker, quiz, and updates."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
import os
from pathlib import Path
import queue
import threading
import webbrowser

from credentials import CredentialError, Credentials
from deepseek_client import AISettings, AISettingsStore
from licensing import LicenseError, LicenseManager, LicenseRemoteBlockedError
from local_data import LocalDataError, LocalDataStore
from models import VERSION
from quiz_models import QuizError
from runtime import InstanceLock, instance_dir, root_dir
from schools import SchoolConfigError, SchoolConfigStore, get_active_school, list_schools, set_active_school
from telemetry import FEEDBACK_CATEGORIES, TelemetryClient
from updater import check_for_updates, load_distribution_config, validate_url
from worker import Worker

# Ensure the compatibility bridge patches Worker / SiteAdapter / LoginForm / models
# consistently even when DesktopController is used without importing app.py first.
from compatibility.xiaoya_improvements import install as _install_xiaoya, save_login_settings as _verified_save_credentials

_install_xiaoya(None)

LABELS = {
    'single_choice': '单选',
    'multiple_choice': '多选',
    'true_false': '判断',
    'fill_blank': '填空',
    'unsupported': '其他',
}

TRUST_PILLARS = [
    {
        'id': 'local_crypto',
        'title': '账号密码仅本机加密保存',
        'detail': '使用当前 Windows 账户 DPAPI 加密存储，联网仅用于更新检查与可一键关闭的匿名活跃统计，绝不上传学号密码、Cookie 或学习记录。',
    },
    {
        'id': 'direct_platform',
        'title': '本机直连学校平台',
        'detail': '所有学习进度与完成核验均通过本机专用 Edge 浏览器完成，支持多校白名单适配，验证码由本人核对。',
    },
    {
        'id': 'manual_submit',
        'title': 'AI 答题绝不自动交卷',
        'detail': '仅向 DeepSeek 发送必要题面与选项，填写后逐题回读，最终提交始终由你本人确认。',
    },
]


def _format_time(value: str) -> str:
    if not value:
        return '历史记录'
    try:
        return datetime.fromisoformat(value).astimezone(timezone(timedelta(hours=8))).strftime('%m-%d %H:%M')
    except ValueError:
        return '历史记录'


def _mask_secret(secret: str) -> str:
    value = (secret or '').strip()
    if not value:
        return ''
    if len(value) <= 8:
        return '●' * len(value)
    return f'{value[:4]}••••{value[-4:]}'


class DesktopController:
    """Thread-safe controller backing the WebView2 desktop frontend."""

    def __init__(self, instance: int = 1, *, data_dir: Path | None = None,
                 program_dir: Path | None = None, local_store: LocalDataStore | None = None,
                 worker_factory=Worker, license_factory=LicenseManager,
                 lock_factory=InstanceLock, folder_picker=None,
                 update_checker=check_for_updates, auto_check_updates: bool = True,
                 auto_refresh_license: bool = True,
                 access_mode: str | None = None,
                 telemetry_factory=TelemetryClient,
                 auto_send_telemetry: bool = True):
        self.instance = instance
        self.program_dir = Path(program_dir) if program_dir is not None else root_dir()
        self.local_store = local_store
        self.worker_factory = worker_factory
        self.license_factory = license_factory
        self.lock_factory = lock_factory
        self.folder_picker = folder_picker
        self.update_checker = update_checker
        self.auto_check_updates = auto_check_updates
        self.auto_refresh_license = auto_refresh_license
        resolved_mode = (access_mode or load_distribution_config().get('access_mode') or 'open').strip().lower()
        self.access_mode = resolved_mode if resolved_mode in ('open', 'license') else 'open'
        self.telemetry_factory = telemetry_factory
        self.auto_send_telemetry = auto_send_telemetry

        self._lock = threading.RLock()
        self._subscribers: set[queue.Queue] = set()
        self._pump_thread: threading.Thread | None = None
        self._pump_stop = threading.Event()
        self._closed_event = threading.Event()

        self.stage = 'setup_data'
        self.setup_error = ''
        self.lock_error = ''
        self.license_error = ''
        self.data_dir: Path | None = None
        self.instance_lock = None
        self.license_manager = None
        self.telemetry: TelemetryClient | None = None
        self.school_store: SchoolConfigStore | None = None
        self.remote_policy: dict = {}
        self._last_quiz_paper_telemetry_id = ''
        self.worker = None

        self.busy = False
        self.closing = False
        self.status_text = '准备就绪。点击“一键登录并读取队列”开始。'
        self.status_level = 'info'
        self.progress = 0.0
        self.observation: dict | None = None
        self.rows: list[dict] = []
        self.current_id = ''
        self.logs: list[str] = []
        self.quiz_tasks: dict[str, dict] = {}
        self.quiz_tasks_loaded = False
        self.quiz_paper: dict = {'paper_id': '', 'title': '', 'state': '', 'questions': []}
        self.update_info: dict = {
            'status': 'idle',
            'current_version': VERSION,
            'latest_version': VERSION,
            'message': '',
            'changelog': [],
        }

        self._after_login_settings = False
        self._select_pending_after_ready = False

        self._bootstrap(explicit_data_dir=data_dir)
        if self.auto_check_updates:
            self.trigger_update_check()

    def _get_local_store(self) -> LocalDataStore:
        if self.local_store is None:
            self.local_store = LocalDataStore()
        return self.local_store

    def _bootstrap(self, *, explicit_data_dir: Path | None):
        if explicit_data_dir is not None:
            self._enter_data_dir(Path(explicit_data_dir))
            return
        try:
            store = self._get_local_store()
            saved = store.load()
            if saved is not None:
                self._enter_data_dir(saved)
                return
            legacy = self.program_dir / 'data'
            if (legacy / 'authorization.lic').is_file():
                try:
                    migrated = store.use_existing(legacy)
                    self._enter_data_dir(migrated)
                    return
                except LocalDataError as exc:
                    self.setup_error = str(exc)
        except LocalDataError as exc:
            self.setup_error = str(exc)
        self.stage = 'setup_data'

    def _enter_data_dir(self, directory: Path):
        self.data_dir = Path(directory)
        lock = self.lock_factory(instance_dir(self.instance, self.data_dir))
        try:
            lock.acquire()
        except RuntimeError as exc:
            self.stage = 'instance_locked'
            self.lock_error = str(exc)
            return
        self.instance_lock = lock
        self.school_store = SchoolConfigStore(self.data_dir / 'school.json')
        set_active_school(self.school_store.load_profile())
        self.telemetry = self.telemetry_factory(self.data_dir)
        if self.access_mode == 'open':
            self.license_manager = None
            self.license_error = ''
            self._start_workspace()
            return
        self.license_manager = self.license_factory(self.program_dir, data_dir=self.data_dir)
        try:
            self.license_manager.require()
        except LicenseError as exc:
            self.stage = 'license'
            self.license_error = str(exc)
            return
        self._start_workspace()

    def _start_workspace(self):
        self.stage = 'workspace'
        self.license_error = ''
        self.worker = self.worker_factory(instance_dir(self.instance, self.data_dir))
        self.worker.authorize = (
            self.license_manager.require
            if self.access_mode == 'license' and self.license_manager is not None
            else None
        )
        self.worker.start()
        self._pump_stop.clear()
        self._closed_event.clear()
        self._pump_thread = threading.Thread(target=self._pump_worker_events, daemon=True, name='XiaoyaWebEventPump')
        self._pump_thread.start()
        if (self.access_mode == 'license' and self.auto_refresh_license and self.license_manager is not None
                and self.license_manager.current_mode() == 'online_lease'
                and self.license_manager.api_base_url()):
            self.trigger_license_refresh()
        if self.auto_send_telemetry:
            self._send_telemetry_async([{'type': 'app_launch', 'dim': '', 'count': 1}])

    def _stop_workspace_for_license(self, reason: str) -> None:
        worker = self.worker
        if worker is not None:
            worker.stop_event.set()
            worker.quit_event.set()
            worker.commands.put(('quit', None))
        self._pump_stop.set()
        self.worker = None
        self.busy = False
        self.stage = 'license'
        self.license_error = reason

    # ------------------------------------------------------------------
    # Event subscription & broadcasting (for SSE clients and unit tests)
    # ------------------------------------------------------------------
    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=256)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, subscriber: queue.Queue) -> None:
        with self._lock:
            self._subscribers.discard(subscriber)

    def _emit(self, event_type: str, data: dict) -> None:
        payload = {'type': event_type, 'data': data}
        with self._lock:
            dead = []
            for subscriber in list(self._subscribers):
                try:
                    subscriber.put_nowait(payload)
                except queue.Full:
                    try:
                        subscriber.get_nowait()
                        subscriber.put_nowait(payload)
                    except queue.Empty:
                        dead.append(subscriber)
            for subscriber in dead:
                self._subscribers.discard(subscriber)

    # ------------------------------------------------------------------
    # State snapshots
    # ------------------------------------------------------------------
    def _build_queue_payload(self) -> dict:
        pending = []
        history = []
        removed_count = 0
        for row in self.rows:
            if row.get('done'):
                verified = bool(row.get('exit_verified_at'))
                history.append({
                    'uid': row['uid'],
                    'title': row['title'],
                    'course': row['course'],
                    'kind': row.get('kind', ''),
                    'completed_at': _format_time(row.get('completed_at', '')),
                    'completed_iso': row.get('completed_at', ''),
                    'verified': verified,
                    'verified_label': '离页复查通过' if verified else '历史记录 · 可复查',
                    'evidence': row.get('evidence', ''),
                })
            elif row.get('removed'):
                removed_count += 1
            else:
                playable = bool(row.get('playable'))
                ambiguous = bool(row.get('ambiguous'))
                state = row['state'] if playable else ('名称重复，需核实' if ambiguous else '需手动处理')
                pending.append({
                    'order': len(pending) + 1,
                    'uid': row['uid'],
                    'title': row['title'],
                    'course': row['course'],
                    'kind': row.get('kind', ''),
                    'deadline': row.get('deadline', ''),
                    'progress': row.get('progress'),
                    'state': state,
                    'playable': playable,
                    'ambiguous': ambiguous,
                    'review': '核' in state or bool(row.get('review_error')),
                    'review_error': row.get('review_error', ''),
                    'is_current': row['uid'] == self.current_id,
                })
        history.sort(key=lambda item: item['completed_iso'], reverse=True)
        return {
            'pending': pending,
            'history': history,
            'removed_count': removed_count,
            'current_id': self.current_id,
        }

    def _build_quiz_tasks_list(self) -> list[dict]:
        return [
            {
                'uid': uid,
                'title': task['title'],
                'course': task['course'],
                'kind': task['kind'],
                'deadline': task.get('deadline', ''),
                'ambiguous': bool(task.get('ambiguous')),
            }
            for uid, task in self.quiz_tasks.items()
        ]

    def _build_deepseek_summary(self) -> dict:
        if self.worker is None:
            return {
                'configured': False,
                'masked_key': '',
                'model': AISettings().model,
                'batch_size': AISettings().batch_size,
                'concurrency': AISettings().concurrency,
                'timeout': AISettings().timeout,
                'status_text': 'DeepSeek 未配置。',
            }
        store = AISettingsStore(self.worker.data_dir.parent / 'deepseek.dat')
        try:
            saved = store.load()
            configured = bool(saved.api_key)
            return {
                'configured': configured,
                'masked_key': _mask_secret(saved.api_key),
                'model': saved.model,
                'batch_size': saved.batch_size,
                'concurrency': saved.concurrency,
                'timeout': saved.timeout,
                'status_text': ('DeepSeek 已配置' if configured else
                                'DeepSeek 未配置。可读取测验和题卷，生成答案前请设置 API 密钥。'),
            }
        except QuizError:
            defaults = AISettings()
            return {
                'configured': False,
                'masked_key': '',
                'model': defaults.model,
                'batch_size': defaults.batch_size,
                'concurrency': defaults.concurrency,
                'timeout': defaults.timeout,
                'status_text': '本机 DeepSeek 设置无法读取，请重新保存密钥。',
            }

    def get_license_info(self) -> dict:
        if self.access_mode == 'open' and self.license_manager is None:
            return {
                'authorized': True,
                'mode': 'open',
                'access_mode': 'open',
                'online_configured': False,
                'machine_code': '',
                'key_masked': '',
                'plan': '开源免费版',
                'name': '开源免激活',
                'expires': '长期可用',
                'lease_until': '',
                'bound_devices': 0,
                'max_devices': 0,
                'can_unbind': False,
                'last_refresh_at': '',
                'blocked_code': '',
                'message': '当前为开源免激活模式：已拥有小雅账号即可直接使用，无需激活码。',
                'data_dir': str(self.data_dir or ''),
            }
        if self.license_manager is None:
            return {
                'authorized': False,
                'mode': 'none',
                'access_mode': self.access_mode,
                'online_configured': False,
                'has_local_lease': False,
                'machine_code': '',
                'key_masked': '',
                'plan': '',
                'name': '',
                'expires': '',
                'lease_until': '',
                'bound_devices': 0,
                'max_devices': 0,
                'can_unbind': False,
                'last_refresh_at': '',
                'blocked_code': '',
                'message': self.license_error,
                'data_dir': '',
            }
        info = self.license_manager.describe()
        info['access_mode'] = self.access_mode
        if not info.get('authorized') and self.license_error:
            info['message'] = self.license_error
        return info

    def _school_extra_dirs(self) -> tuple[Path, ...]:
        if self.school_store is not None:
            return self.school_store.extra_dirs
        if self.data_dir is not None:
            return (self.data_dir / 'schools',)
        return ()

    def get_school_info(self) -> dict:
        active = get_active_school()
        return {
            'active': active.to_public_dict(),
            'schools': [s.to_public_dict() for s in list_schools(extra_dirs=self._school_extra_dirs())],
        }

    def set_school(self, school_id: str) -> dict:
        with self._lock:
            if self.busy:
                return {'ok': False, 'error': '请先停止当前运行中的任务，再切换学校配置。'}
            try:
                if self.school_store is not None:
                    profile = self.school_store.save_id(school_id)
                else:
                    profile = set_active_school(school_id)
                set_active_school(profile)
            except (SchoolConfigError, OSError) as exc:
                return {'ok': False, 'error': str(exc)}
            info = self.get_school_info()
            tel = self.get_telemetry_info()
            self._set_status(f'已切换至 {profile.name}（{profile.learning_host}）。', 'success')
        self._emit('school', info)
        self._emit('telemetry', tel)
        return {'ok': True, 'school': info}

    def get_telemetry_info(self) -> dict:
        school_id = get_active_school().id
        if self.telemetry is None:
            cfg = load_distribution_config()
            base = {
                'enabled': True,
                'install_id': '',
                'telemetry_configured': bool(cfg.get('telemetry_url')),
                'feedback_configured': bool(cfg.get('feedback_url')),
                'github_url': cfg.get('github_url', ''),
                'community_url': cfg.get('community_url', ''),
                'last_error_code': '',
                'sample_payload': {},
            }
        else:
            base = self.telemetry.status(school_id=school_id, access_mode=self.access_mode)
        rp = self.remote_policy or {}
        base['github_url'] = rp.get('github_url') or base.get('github_url', '')
        base['community_url'] = rp.get('community_url') or base.get('community_url', '')
        base['community_notice'] = rp.get('community_notice', '')
        base['maintenance_enabled'] = bool(rp.get('maintenance_enabled', False))
        base['maintenance_message'] = rp.get('maintenance_message', '')
        base['feedback_categories'] = [
            {'id': k, 'label': v} for k, v in FEEDBACK_CATEGORIES.items()
        ]
        return base

    def set_telemetry_enabled(self, enabled: bool) -> dict:
        with self._lock:
            if self.telemetry is None:
                return {'ok': False, 'error': '尚未初始化本机资料目录。'}
            self.telemetry.set_enabled(bool(enabled))
            info = self.get_telemetry_info()
        self._emit('telemetry', info)
        return {'ok': True, 'telemetry': info}

    def reset_telemetry_id(self) -> dict:
        with self._lock:
            if self.telemetry is None:
                return {'ok': False, 'error': '尚未初始化本机资料目录。'}
            self.telemetry.reset_install_id()
            info = self.get_telemetry_info()
        self._emit('telemetry', info)
        return {'ok': True, 'telemetry': info}

    def _send_telemetry_async(self, events: list[dict]) -> None:
        tel = self.telemetry
        if tel is None or not tel.enabled or not tel.telemetry_url():
            return
        school_id = get_active_school().id
        mode = self.access_mode

        def runner():
            res = tel.send_heartbeat(school_id=school_id, access_mode=mode, events=events)
            if isinstance(res, dict) and res.get('ok') and isinstance(res.get('policy'), dict):
                with self._lock:
                    self.remote_policy = dict(res['policy'])
                    info = self.get_telemetry_info()
                self._emit('telemetry', info)

        threading.Thread(target=runner, daemon=True, name='XiaoyaTelemetry').start()

    def submit_feedback(self, category: str, message: str, contact: str = '',
                        include_error_code: bool = True) -> dict:
        with self._lock:
            tel = self.telemetry
            school_id = get_active_school().id
            err_code = tel.last_error_code if (tel is not None and include_error_code) else ''
        if tel is None:
            return {'ok': False, 'error': '请先完成资料目录初始化后再提交反馈。'}
        return tel.submit_feedback(
            category=category,
            message=message,
            contact=contact,
            school_id=school_id,
            error_code=err_code,
        )

    def get_login_settings(self) -> dict:
        if self.worker is None:
            return {'has_saved': False, 'username': '', 'enabled': True, 'can_switch': False, 'notice': ''}
        can_switch = callable(getattr(self.worker, 'switch_account', None))
        notice = ''
        try:
            saved = self.worker.credentials.load()
        except CredentialError:
            saved = None
            notice = '原登录资料无法在本机读取，请重新填写并保存。'
        return {
            'has_saved': bool(saved and saved.username and saved.password),
            'username': saved.username if saved else '',
            'enabled': bool(saved.enabled) if saved else True,
            'can_switch': can_switch,
            'notice': notice,
        }

    def snapshot(self) -> dict:
        with self._lock:
            return {
                'version': VERSION,
                'instance': self.instance,
                'access_mode': self.access_mode,
                'stage': self.stage,
                'setup_error': self.setup_error,
                'lock_error': self.lock_error,
                'license': self.get_license_info(),
                'school': self.get_school_info(),
                'telemetry': self.get_telemetry_info(),
                'busy': self.busy,
                'closing': self.closing,
                'status_text': self.status_text,
                'status_level': self.status_level,
                'progress': self.progress,
                'observation': self.observation,
                'queue': self._build_queue_payload(),
                'logs': list(self.logs[-120:]),
                'quiz_tasks': self._build_quiz_tasks_list(),
                'quiz_tasks_loaded': self.quiz_tasks_loaded,
                'quiz_paper': self.quiz_paper,
                'deepseek': self._build_deepseek_summary(),
                'login': self.get_login_settings(),
                'update': dict(self.update_info),
                'trust_pillars': TRUST_PILLARS,
            }

    # ------------------------------------------------------------------
    # Setup & License Actions
    # ------------------------------------------------------------------
    def setup_use_default(self) -> dict:
        with self._lock:
            if self.stage != 'setup_data':
                return {'ok': True, 'snapshot': self.snapshot()}
            try:
                chosen = self._get_local_store().use_default()
            except LocalDataError as exc:
                self.setup_error = str(exc)
                return {'ok': False, 'error': str(exc), 'snapshot': self.snapshot()}
            self.setup_error = ''
            self._enter_data_dir(chosen)
            snap = self.snapshot()
        self._emit('snapshot', snap)
        return {'ok': True, 'snapshot': snap}

    def setup_use_existing(self, folder_path: str | None = None) -> dict:
        with self._lock:
            if self.stage != 'setup_data':
                return {'ok': True, 'snapshot': self.snapshot()}
        chosen_path = (folder_path or '').strip()
        if not chosen_path:
            if not callable(self.folder_picker):
                return {'ok': False, 'error': '请选择旧版解压目录或 data 目录。'}
            picked = self.folder_picker(str(self.program_dir.parent))
            if not picked:
                return {'ok': False, 'cancelled': True}
            chosen_path = str(picked)
        with self._lock:
            try:
                chosen = self._get_local_store().use_existing(
                    Path(chosen_path),
                    require_license=(self.access_mode == 'license'),
                )
            except LocalDataError as exc:
                self.setup_error = str(exc)
                return {'ok': False, 'error': str(exc), 'snapshot': self.snapshot()}
            self.setup_error = ''
            self._enter_data_dir(chosen)
            snap = self.snapshot()
        self._emit('snapshot', snap)
        return {'ok': True, 'snapshot': snap}

    def activate_license(self, code: str, device_label: str = 'Windows 设备') -> dict:
        with self._lock:
            if self.data_dir is None:
                return {'ok': False, 'error': '尚未选择本机资料目录。'}
            if self.license_manager is None:
                self.license_manager = self.license_factory(self.program_dir, data_dir=self.data_dir)
            try:
                self.license_manager.activate(code or '', device_label=device_label)
            except LicenseError as exc:
                self.license_error = str(exc)
                return {'ok': False, 'error': str(exc)}
            self.license_error = ''
            if self.stage == 'license':
                self._start_workspace()
            snap = self.snapshot()
        self._emit('snapshot', snap)
        return {'ok': True, 'snapshot': snap}

    def trigger_license_refresh(self) -> None:
        def runner():
            self.refresh_license_now(silent=True)

        threading.Thread(target=runner, daemon=True, name='XiaoyaLicenseRefresher').start()

    def refresh_license_now(self, *, silent: bool = False) -> dict:
        with self._lock:
            mgr = self.license_manager
        if mgr is None:
            return {'ok': False, 'error': '尚未初始化本机授权模块。'}
        try:
            res = mgr.refresh()
        except LicenseRemoteBlockedError as exc:
            with self._lock:
                self._stop_workspace_for_license(str(exc))
                snap = self.snapshot()
            self._emit('snapshot', snap)
            if silent:
                self._emit('alert', {'title': '授权状态已变更', 'message': str(exc)})
            return {'ok': False, 'blocked': True, 'code': exc.code, 'error': str(exc), 'snapshot': snap}
        except LicenseError as exc:
            if not silent:
                return {'ok': False, 'error': str(exc)}
            return {'ok': False, 'error': str(exc)}
        with self._lock:
            self.license_error = ''
            lic_info = self.get_license_info()
            if self.stage == 'license' and lic_info.get('authorized'):
                self._start_workspace()
                snap = self.snapshot()
            else:
                snap = None
        if snap is not None:
            self._emit('snapshot', snap)
        else:
            self._emit('license', lic_info)
        return {'ok': True, 'status': res.get('status', 'ok'), 'message': res.get('message', '授权已刷新。'), 'license': lic_info}

    def unbind_license(self) -> dict:
        with self._lock:
            if self.license_manager is None:
                return {'ok': False, 'error': '尚未初始化本机授权模块。'}
            if self.busy:
                return {'ok': False, 'error': '请先停止当前运行中的任务，再执行本机解绑。'}
            mgr = self.license_manager
        try:
            res = mgr.unbind()
        except LicenseError as exc:
            return {'ok': False, 'error': str(exc)}
        with self._lock:
            self._stop_workspace_for_license('')
            snap = self.snapshot()
        self._emit('snapshot', snap)
        return {'ok': True, 'message': res.get('message', '本机已解绑。'), 'snapshot': snap}

    # ------------------------------------------------------------------
    # Worker event pump
    # ------------------------------------------------------------------
    def _set_status(self, text: str, level: str = 'info') -> None:
        self.status_text = text
        self.status_level = level
        self._emit('status', {'text': text, 'level': level, 'busy': self.busy, 'progress': self.progress})

    def _pump_worker_events(self):
        while not self._pump_stop.is_set():
            if self.worker is None:
                break
            try:
                event, payload = self.worker.events.get(timeout=0.1)
            except queue.Empty:
                if self.closing and not self.worker.is_alive():
                    self._closed_event.set()
                    break
                continue
            self.process_worker_event(event, payload)
            if event == 'closed':
                self._closed_event.set()
                break

    def process_worker_event(self, event: str, payload) -> None:
        """Process one event from Worker.events (also directly callable in unit tests)."""
        auto_select = False
        alert_message = None
        emit_events: list[tuple[str, dict]] = []

        with self._lock:
            if event == 'busy':
                self.busy = bool(payload) or self.closing
                if not self.busy:
                    self.observation = None
                emit_events.append(('status', {
                    'text': self.status_text,
                    'level': self.status_level,
                    'busy': self.busy,
                    'progress': self.progress,
                }))
            elif event == 'queue':
                self.rows = payload['tasks']
                self.current_id = payload['current_id']
                emit_events.append(('queue', self._build_queue_payload()))
            elif event == 'log':
                entry = str(payload)
                self.logs.append(entry)
                if len(self.logs) > 500:
                    self.logs = self.logs[-500:]
                summary = entry.split('  ', 1)[-1]
                self.status_text = summary
                self.status_level = 'info'
                if self._select_pending_after_ready and '队列已就绪：' in entry:
                    self._select_pending_after_ready = False
                    auto_select = True
                if self.auto_send_telemetry:
                    if '队列已就绪：' in entry:
                        self._send_telemetry_async([{'type': 'queue_sync', 'dim': '', 'count': 1}])
                    elif '已确认平台完成并刷新核实：' in entry:
                        self._send_telemetry_async([{'type': 'task_completed', 'dim': '', 'count': 1}])
                emit_events.append(('log', {'entry': entry, 'summary': summary}))
            elif event == 'error':
                msg = str(payload)
                self.status_text = msg
                self.status_level = 'error'
                if self.telemetry is not None:
                    code = self.telemetry.note_error(msg)
                    if self.auto_send_telemetry:
                        self._send_telemetry_async([{'type': 'error_occurred', 'dim': code, 'count': 1}])
                emit_events.append(('status', {'text': msg, 'level': 'error', 'busy': self.busy, 'progress': self.progress}))
                if not self.closing:
                    alert_message = msg
            elif event == 'quiz_error':
                msg = str(payload)
                self.status_text = msg
                self.status_level = 'error'
                if self.telemetry is not None:
                    code = self.telemetry.note_error(msg)
                    if self.auto_send_telemetry:
                        self._send_telemetry_async([{'type': 'error_occurred', 'dim': code, 'count': 1}])
                emit_events.append(('status', {'text': msg, 'level': 'error', 'busy': self.busy, 'progress': self.progress}))
            elif event == 'observation':
                prog = payload.get('progress')
                if prog is not None:
                    self.progress = float(prog)
                rate = payload.get('rate', 1)
                prog_text = '未知' if prog is None else f'{prog:g}%'
                self.observation = {
                    'title': payload.get('title', ''),
                    'progress': prog,
                    'rate': rate,
                }
                self.status_text = f'{payload.get("title", "")} · 平台已观看 {prog_text} · 实际 {rate:g}×'
                self.status_level = 'info'
                emit_events.append(('observation', {
                    'observation': self.observation,
                    'progress': self.progress,
                    'status_text': self.status_text,
                }))
            elif event == 'task_progress':
                uid, percent = payload
                for row in self.rows:
                    if row['uid'] == uid:
                        row['progress'] = percent
                        break
                emit_events.append(('task_progress', {'uid': uid, 'progress': percent}))
            elif event == 'quiz_tasks':
                tasks: dict[str, dict] = {}
                for task in payload:
                    uid = task['uid']
                    if uid in tasks:
                        tasks[uid]['ambiguous'] = True
                    else:
                        tasks[uid] = dict(task)
                self.quiz_tasks = tasks
                self.quiz_tasks_loaded = True
                emit_events.append(('quiz_tasks', {
                    'loaded': True,
                    'tasks': self._build_quiz_tasks_list(),
                }))
            elif event == 'quiz':
                questions = [
                    {**q, 'kind_label': LABELS.get(q.get('kind', ''), '其他')}
                    for q in payload.get('questions', [])
                ]
                if not questions:
                    self.quiz_paper = {'paper_id': '', 'title': '', 'state': '', 'questions': []}
                else:
                    self.quiz_paper = {
                        'paper_id': payload.get('paper_id') or payload.get('title', ''),
                        'title': payload.get('title') or '当前题卷',
                        'state': payload.get('state', ''),
                        'questions': questions,
                    }
                    pid = self.quiz_paper['paper_id']
                    if self.auto_send_telemetry and pid and pid != self._last_quiz_paper_telemetry_id:
                        self._last_quiz_paper_telemetry_id = pid
                        self._send_telemetry_async([{'type': 'quiz_used', 'dim': '', 'count': 1}])
                emit_events.append(('quiz', self.quiz_paper))
            elif event == 'closed':
                emit_events.append(('closed', {}))

        for ev_type, ev_data in emit_events:
            self._emit(ev_type, ev_data)
        if auto_select:
            self._emit('action', {'name': 'auto_select_pending'})
        if alert_message:
            self._emit('alert', {'title': '任务已暂停', 'message': alert_message})

    # ------------------------------------------------------------------
    # Workspace commands
    # ------------------------------------------------------------------
    def _send(self, command: str, payload=None) -> dict:
        with self._lock:
            if self.worker is None or self.stage != 'workspace':
                return {'ok': False, 'error': '工作区尚未就绪。'}
            if self.busy or self.closing:
                return {'ok': False, 'error': '当前正在执行任务，请等待完成或先点击停止。'}
            self.busy = True
            self.worker.commands.put((command, payload))
            status_payload = {
                'text': self.status_text,
                'level': self.status_level,
                'busy': True,
                'progress': self.progress,
            }
        self._emit('status', status_payload)
        return {'ok': True}

    def command_login_read(self) -> dict:
        with self._lock:
            if self.worker is None or self.stage != 'workspace':
                return {'ok': False, 'error': '工作区尚未就绪。'}
            if self.busy or self.closing:
                return {'ok': False, 'error': '当前正在执行任务，请先停止。'}
            try:
                saved = self.worker.credentials.load()
            except CredentialError:
                saved = None
            if not saved or not saved.enabled or not saved.username or not saved.password:
                self._after_login_settings = True
                self._set_status('请先填写本实例账号密码，勾选自动登录并保存；保存后继续读取队列。', 'warning')
                return {'ok': False, 'needs_login_settings': True, 'error': self.status_text}
            self._select_pending_after_ready = True
        return self._send('login_read')

    def command_read(self) -> dict:
        return self._send('read')

    def command_edit(self, action: str, ids: list[str] | None = None) -> dict:
        ids = list(ids or [])
        if action not in ('remove', 'restore', 'reset'):
            return {'ok': False, 'error': '不支持的队列调整操作。'}
        if action != 'restore' and not ids:
            with self._lock:
                self._set_status('请先选择需要调整的任务。', 'warning')
            return {'ok': False, 'error': '请先选择需要调整的任务。'}
        return self._send('edit', (action, ids))

    def _validate_speed(self, speed_value, experimental: bool) -> tuple[float | None, str]:
        try:
            speed = float(speed_value)
        except (TypeError, ValueError):
            return None, '请选择有效倍速。'
        if speed > 4 and not experimental:
            return None, '4倍速可直接使用；超过4倍需要勾选实验倍速。'
        if not 0.5 <= speed <= 8:
            return None, '倍速应在0.5至8之间。'
        return speed, ''

    def command_start_selected(self, ids: list[str] | None, speed_value, experimental: bool, *, preview: bool = False) -> dict:
        chosen = list(ids or [])
        if not chosen:
            with self._lock:
                self._set_status('请先选择自主观看任务，或点击“选中未完成自主观看”。', 'warning')
            return {'ok': False, 'error': '请先选择自主观看任务。'}
        speed, err = self._validate_speed(speed_value, bool(experimental))
        if err:
            with self._lock:
                self._set_status(err, 'warning')
            return {'ok': False, 'error': err}
        return self._send('run', (chosen, speed, bool(experimental), bool(preview)))

    def command_start_from(self, ids: list[str] | None, speed_value, experimental: bool) -> dict:
        selected = set(ids or [])
        if not selected:
            with self._lock:
                self._set_status('请选择一个起点任务。', 'warning')
            return {'ok': False, 'error': '请选择一个起点任务。'}
        with self._lock:
            visible = [r for r in self.rows if not r.get('removed')]
            indices = [i for i, r in enumerate(visible) if r['uid'] in selected]
            if not indices:
                self._set_status('所选起点不在当前待办列表中。', 'warning')
                return {'ok': False, 'error': '所选起点不在当前待办列表中。'}
            start = min(indices)
            run_ids = [r['uid'] for r in visible[start:] if r.get('playable') and not r.get('done')]
        return self.command_start_selected(run_ids, speed_value, experimental, preview=False)

    def command_resume(self, speed_value, experimental: bool) -> dict:
        with self._lock:
            visible = [r for r in self.rows if not r.get('removed')]
            run_ids: list[str] = []
            if self.current_id:
                index = next((i for i, r in enumerate(visible) if r['uid'] == self.current_id), None)
                if index is not None:
                    run_ids = [r['uid'] for r in visible[index:] if r.get('playable') and not r.get('done')]
            if not run_ids:
                run_ids = [r['uid'] for r in self.rows if r.get('playable') and not r.get('done') and not r.get('removed')]
        return self.command_start_selected(run_ids, speed_value, experimental, preview=False)

    def command_review_completed(self, ids: list[str] | None = None) -> dict:
        return self._send('review', list(ids or []))

    def command_rebind_account(self) -> dict:
        return self._send('account_rebind')

    def command_stop(self) -> dict:
        with self._lock:
            if self.worker is None:
                return {'ok': False, 'error': '工作区尚未就绪。'}
            self.worker.stop_event.set()
            self._set_status('正在停止，已记录的进度会保留。', 'info')
        return {'ok': True}

    # ------------------------------------------------------------------
    # Login settings & Account switch
    # ------------------------------------------------------------------
    def save_login(self, username: str, password: str, enabled: bool, *, keep_existing_password: bool = False) -> dict:
        with self._lock:
            if self.worker is None:
                return {'ok': False, 'error': '工作区尚未就绪。'}
            if self.busy:
                return {'ok': False, 'error': '请先停止当前任务，再修改本实例登录设置。'}
            can_switch = callable(getattr(self.worker, 'switch_account', None))
            try:
                saved = self.worker.credentials.load()
            except CredentialError:
                saved = None
            clean_user = (username or '').strip()
            actual_password = password if password else (saved.password if keep_existing_password and saved else '')
            if can_switch and saved and saved.username.strip() != clean_user:
                return {'ok': False, 'error': '账号已更改，请点击“切换账号并登录”；旧队列和浏览器资料会先备份。'}
            creds = Credentials(clean_user, actual_password, bool(enabled))
            try:
                _verified_save_credentials(self.worker.credentials, creds)
            except CredentialError as exc:
                return {'ok': False, 'error': str(exc)}
            resume = self._after_login_settings
            self._after_login_settings = False
            self._set_status(f'账号实例{self.instance}登录资料已加密保存并校验；该实例队列独立保留。', 'success')
            login_info = self.get_login_settings()
        self._emit('login', login_info)
        if resume and creds.enabled:
            self.command_login_read()
        return {'ok': True, 'login': login_info, 'resumed': bool(resume and creds.enabled)}

    def switch_login(self, username: str, password: str, enabled: bool) -> dict:
        with self._lock:
            if self.worker is None:
                return {'ok': False, 'error': '工作区尚未就绪。'}
            if self.busy:
                return {'ok': False, 'error': '请先停止当前任务，再切换账号。'}
            creds = Credentials((username or '').strip(), password or '', bool(enabled))
            if not creds.username or not creds.password:
                return {'ok': False, 'error': '请填写新账号和密码。'}
            self._after_login_settings = False
            self._select_pending_after_ready = True
        return self._send('switch_login_read', creds)

    def clear_login(self) -> dict:
        with self._lock:
            if self.worker is None:
                return {'ok': False, 'error': '工作区尚未就绪。'}
            if self.busy:
                return {'ok': False, 'error': '请先停止当前任务。'}
            try:
                self.worker.credentials.clear()
            except CredentialError as exc:
                return {'ok': False, 'error': str(exc)}
            self._after_login_settings = False
            self._set_status('已清除本实例保存的登录资料；队列和浏览器现有登录状态保留。', 'info')
            login_info = self.get_login_settings()
        self._emit('login', login_info)
        return {'ok': True, 'login': login_info}

    # ------------------------------------------------------------------
    # Quiz & DeepSeek commands
    # ------------------------------------------------------------------
    def _clear_paper_local(self) -> None:
        self.quiz_paper = {'paper_id': '', 'title': '', 'state': '', 'questions': []}
        self._emit('quiz', self.quiz_paper)

    def command_quiz_tasks(self) -> dict:
        return self._send('quiz_tasks')

    def command_quiz_open(self, uid: str) -> dict:
        with self._lock:
            if self.busy or self.closing:
                return {'ok': False, 'error': '当前正在执行任务，请稍候。'}
            task = self.quiz_tasks.get(uid or '')
            if not task:
                self._set_status('请先选中一项测验或作业。', 'warning')
                return {'ok': False, 'error': '请先选中一项测验或作业。'}
            if task.get('ambiguous'):
                self._clear_paper_local()
                msg = '请在专用浏览器手动打开重名测验，再点“读取当前题卷”。'
                self._set_status(msg, 'warning')
                return {'ok': False, 'error': msg}
            self._clear_paper_local()
            self._set_status('正在读取题卷，读取成功后自动打开。', 'info')
        return self._send('quiz_open', uid)

    def command_quiz_read(self, *, bound: bool = False) -> dict:
        with self._lock:
            if self.busy or self.closing:
                return {'ok': False, 'error': '当前正在执行任务，请稍候。'}
            self._clear_paper_local()
            self._set_status('正在读取题卷，读取成功后自动打开。', 'info')
        return self._send('quiz_read', 'bound' if bound else None)

    def command_quiz_answer(self, mode: str, selected_ids: list[str] | None = None) -> dict:
        if mode not in ('quiz_generate', 'quiz_fill', 'quiz_fast'):
            return {'ok': False, 'error': '不支持的答题操作。'}
        needs_key = mode in ('quiz_generate', 'quiz_fast')
        with self._lock:
            if self.busy or self.closing:
                return {'ok': False, 'error': '当前正在执行任务，请稍候。'}
            if not self.quiz_paper.get('questions'):
                msg = '请选中测验并打开题卷，或在专用浏览器进入答题页后点“读取当前题卷”。'
                self._set_status(msg, 'warning')
                return {'ok': False, 'error': msg}
            if needs_key and not self._build_deepseek_summary()['configured']:
                return {'ok': False, 'needs_deepseek_settings': True, 'error': '请先配置 DeepSeek API 密钥。'}
        return self._send(mode, list(selected_ids or []))

    def save_deepseek_settings(self, api_key: str, model: str, batch_size, concurrency, timeout,
                               *, keep_existing_key: bool = False) -> dict:
        with self._lock:
            if self.worker is None:
                return {'ok': False, 'error': '工作区尚未就绪。'}
            if self.busy:
                return {'ok': False, 'error': '请先停止当前任务，再修改 DeepSeek 设置。'}
            store = AISettingsStore(self.worker.data_dir.parent / 'deepseek.dat')
            actual_key = (api_key or '').strip()
            if not actual_key and keep_existing_key:
                try:
                    actual_key = store.load().api_key
                except QuizError:
                    actual_key = ''
            try:
                config = AISettings(
                    actual_key,
                    (model or '').strip(),
                    int(batch_size),
                    int(concurrency),
                    int(timeout),
                )
                store.save(config)
            except (QuizError, ValueError, OSError) as exc:
                msg = str(exc) if isinstance(exc, QuizError) else '保存失败：请检查密钥、模型名称、题数、并发、超时及写入权限。'
                return {'ok': False, 'error': msg}
            summary = self._build_deepseek_summary()
            self._set_status('DeepSeek 设置已加密保存，可以生成答案。', 'success')
        self._emit('deepseek', summary)
        return {'ok': True, 'deepseek': summary}

    # ------------------------------------------------------------------
    # Updates & system helpers
    # ------------------------------------------------------------------
    def trigger_update_check(self) -> None:
        def worker():
            result = self.update_checker(VERSION)
            with self._lock:
                self.update_info = result
            self._emit('update', result)

        threading.Thread(target=worker, daemon=True, name='XiaoyaUpdateChecker').start()

    def check_updates_now(self) -> dict:
        result = self.update_checker(VERSION)
        with self._lock:
            self.update_info = result
        self._emit('update', result)
        return {'ok': True, 'update': result}

    def open_external_url(self, url: str) -> dict:
        try:
            allow_localhost = bool(
                os.environ.get('XIAOYA_UPDATE_URL', '').strip()
                or os.environ.get('XIAOYA_SERVER_URL', '').strip()
            )
            safe = validate_url(url, allow_localhost=allow_localhost)
        except ValueError as exc:
            return {'ok': False, 'error': str(exc)}
        if not safe:
            return {'ok': False, 'error': '地址为空。'}
        webbrowser.open(safe)
        return {'ok': True}

    def open_data_dir(self) -> dict:
        if self.data_dir is None or not self.data_dir.is_dir():
            return {'ok': False, 'error': '资料目录尚未初始化。'}
        try:
            os.startfile(str(self.data_dir))
            return {'ok': True}
        except OSError as exc:
            return {'ok': False, 'error': f'无法打开目录：{exc}'}

    # ------------------------------------------------------------------
    # Clean shutdown
    # ------------------------------------------------------------------
    def shutdown(self, timeout: float = 12.0) -> None:
        with self._lock:
            if self.closing:
                return
            self.closing = True
            self.busy = True
            worker = self.worker
            if worker is not None:
                worker.stop_event.set()
                worker.quit_event.set()
                worker.commands.put(('quit', None))
                self._set_status('正在保存并关闭本实例的专用浏览器…', 'info')
        if worker is not None and worker.is_alive():
            self._closed_event.wait(timeout=timeout)
            worker.join(timeout=2.0)
        self._pump_stop.set()
        if self.instance_lock is not None:
            try:
                self.instance_lock.release()
            except Exception:
                pass
            self.instance_lock = None
