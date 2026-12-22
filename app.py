"""Small Windows GUI for the Xiaoya video queue."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import queue
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox, ttk

from models import VERSION
from credentials import CredentialError, Credentials
from runtime import InstanceLock, instance_dir, root_dir
from worker import Worker


class App:
    def __init__(self, root, instance: int, *, data_dir: Path | None = None):
        self.root, self.instance = root, instance
        self.worker = Worker(instance_dir(instance, data_dir))
        self.rows = []
        self.current_id = ''
        self.busy = False
        self.closing = False
        self.buttons = []
        self._poll_job = None
        from ui_layout import build_ui
        build_ui(self, root, instance)
        from licensing import LicenseManager
        self.license_manager = LicenseManager(root_dir(), data_dir=data_dir)
        self.worker.authorize = self.license_manager.require
        self.worker.start()
        self._poll_job = root.after(100, self.poll)

    def button(self, parent, text, command):
        b = ttk.Button(parent, text=text, command=command)
        b.pack(side='left', padx=(0, 6), ipady=4)
        self.buttons.append(b)
        return b

    def send(self, command, payload=None):
        if self.busy or self.closing:
            return
        self.set_busy(True)
        self.worker.commands.put((command, payload))

    def set_busy(self, busy):
        self.busy = busy
        for b in self.buttons:
            b.state(['disabled'] if busy else ['!disabled'])
        self.rate.configure(state='disabled' if busy else 'readonly')
        self.speed_check.state(['disabled'] if busy else ['!disabled'])
        self.stop_button.state(['!disabled'] if busy else ['disabled'])

    def show_page(self, name):
        if name == self.active_page:
            return
        if self.active_page is not None:
            self.pages[self.active_page].grid_remove()
            self.nav_buttons[self.active_page].configure(style='Rail.TButton')
        self.active_page = name
        self.pages[name].grid()
        self.nav_buttons[name].configure(style='RailActive.TButton')
        self.page_heading.set(self.page_titles[name])

    def selected(self):
        return list(self.tree.selection())

    def login_settings(self):
        try:
            saved = self.worker.credentials.load()
        except CredentialError as exc:
            messagebox.showwarning('登录设置', str(exc), parent=self.root)
            saved = None
        window = tk.Toplevel(self.root)
        window.title(f'账号实例{self.instance} · 自动登录设置')
        window.transient(self.root)
        window.resizable(False, False)
        frame = ttk.Frame(window, padding=22)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='本实例固定使用一个账号；其他账号请用其他实例。').grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 12))
        username = tk.StringVar(value=saved.username if saved else '')
        password = tk.StringVar(value=saved.password if saved else '')
        enabled = tk.BooleanVar(value=saved.enabled if saved else True)
        ttk.Label(frame, text='手机号 / 账号').grid(row=1, column=0, sticky='w', padx=(0, 12))
        account_entry = ttk.Entry(frame, textvariable=username, width=35)
        account_entry.grid(row=1, column=1, pady=6)
        ttk.Label(frame, text='密码').grid(row=2, column=0, sticky='w')
        ttk.Entry(frame, textvariable=password, show='●', width=35).grid(row=2, column=1, pady=6)
        ttk.Checkbutton(frame, text='自动填写并登录（登录过期时也尝试一次）', variable=enabled).grid(row=3, column=0, columnspan=2, sticky='w', pady=10)
        ttk.Label(frame, text='使用当前 Windows 用户加密保存，不进入发布包。\n遇到验证码时等待你在浏览器完成，再继续原任务。', foreground='#666666').grid(row=4, column=0, columnspan=2, sticky='w')
        buttons = ttk.Frame(frame)
        buttons.grid(row=5, column=0, columnspan=2, sticky='e', pady=(18, 0))

        def save():
            try:
                self.worker.credentials.save(Credentials(username.get(), password.get(), enabled.get()))
            except CredentialError as exc:
                messagebox.showwarning('未保存', str(exc), parent=window)
                return
            self.status.set('本实例登录设置已加密保存；打开专用浏览器时使用，已有登录状态会直接复用。')
            password.set('')
            window.destroy()

        def clear():
            try:
                self.worker.credentials.clear()
            except CredentialError as exc:
                messagebox.showwarning('未清除', str(exc), parent=window)
                return
            self.status.set('已清除保存的账号密码；浏览器现有登录状态仍保留。')
            password.set('')
            window.destroy()

        ttk.Button(buttons, text='清除保存资料', command=clear).pack(side='left', padx=6)
        ttk.Button(buttons, text='保存', command=save).pack(side='left', padx=6)
        window.bind('<Return>', lambda event: save())
        window.bind('<Escape>', lambda event: window.destroy())
        window.grab_set()
        account_entry.focus_set()

    def edit(self, action):
        ids = self.selected()
        if action not in ('restore',) and not ids:
            self.status.set('请先选择需要调整的任务。')
            return
        self.send('edit', (action, ids))

    def select_pending(self):
        ids = [r['uid'] for r in self.rows if r['playable'] and not r['done'] and not r['removed']]
        self.tree.selection_set(ids)

    def start_selected(self, preview=False, ids=None):
        ids = ids if ids is not None else self.selected()
        if not ids:
            self.status.set('请先选择视频任务，或点击“选择未完成视频”。')
            return
        speed = float(self.rate.get())
        if speed > 2 and not self.experimental.get():
            messagebox.showinfo('倍速选择', '超过2倍属于实验倍速，请先勾选实验倍速，或选择2倍以内。', parent=self.root)
            return
        self.send('run', (ids, speed, self.experimental.get(), preview))

    def start_from(self):
        ids = self.selected()
        if not ids:
            self.status.set('请选择一个起点。')
            return
        visible = [r for r in self.rows if not r['removed']]
        start = min(i for i, r in enumerate(visible) if r['uid'] in ids)
        self.start_selected(ids=[r['uid'] for r in visible[start:] if r['playable'] and not r['done']])

    def resume(self):
        if self.current_id:
            visible = [r for r in self.rows if not r['removed']]
            index = next((i for i, r in enumerate(visible) if r['uid'] == self.current_id), None)
            if index is not None:
                self.start_selected(ids=[r['uid'] for r in visible[index:] if r['playable'] and not r['done']])
                return
        self.select_pending()
        self.start_selected()

    def stop(self):
        self.worker.stop_event.set()
        self.status.set('正在停止，已记录的进度会保留。')

    def append_log(self, text):
        self.log_text.configure(state='normal')
        self.log_text.insert('end', text + '\n')
        lines = int(self.log_text.index('end-1c').split('.')[0])
        if lines > 500:
            self.log_text.delete('1.0', f'{lines - 500}.0')
        self.log_text.see('end')
        self.log_text.configure(state='disabled')

    def render(self, payload):
        selection = set(self.selected())
        history_selection = set(self.history_tree.selection())
        self.rows, self.current_id = payload['tasks'], payload['current_id']
        pending = [r for r in self.rows if not r['removed'] and not r['done']]
        history = [r for r in self.rows if r['done']]
        existing = set(self.tree.get_children())
        for i, r in enumerate(pending, 1):
            state = r['state'] if r['playable'] else ('名称重复，需核实' if r['ambiguous'] else '需手动处理')
            tags = ('manual',) if not r['playable'] else (('review',) if '核' in state else ())
            values = (i, r['title'], r['course'], r['kind'], self.percent(r['progress']), state)
            if r['uid'] in existing:
                self.tree.item(r['uid'], values=values, tags=tags)
                self.tree.move(r['uid'], '', i - 1)
                existing.remove(r['uid'])
            else:
                self.tree.insert('', 'end', iid=r['uid'], values=values, tags=tags)
        for uid in existing:
            self.tree.delete(uid)
        self.tree.selection_set([uid for uid in selection if self.tree.exists(uid)])
        old = set(self.history_tree.get_children())
        for r in sorted(history, key=lambda item: item.get('completed_at', ''), reverse=True):
            verified = bool(r.get('exit_verified_at'))
            values = (r['title'], r['course'], self.format_time(r.get('completed_at', '')),
                      '✓ 离页复查通过' if verified else '历史记录 · 可复查')
            if r['uid'] in old:
                self.history_tree.item(r['uid'], values=values, tags=('verified',) if verified else ())
                old.remove(r['uid'])
            else:
                self.history_tree.insert('', 'end', iid=r['uid'], values=values, tags=('verified',) if verified else ())
        for uid in old:
            self.history_tree.delete(uid)
        self.history_tree.selection_set([uid for uid in history_selection if self.history_tree.exists(uid)])
        self.nav_labels['pending'].set(f'待办队列  {len(pending)}')
        self.nav_labels['history'].set(f'已完成  {len(history)}')

    @staticmethod
    def format_time(value):
        if not value:
            return '历史记录'
        try:
            from datetime import datetime, timezone, timedelta
            return datetime.fromisoformat(value).astimezone(timezone(timedelta(hours=8))).strftime('%m-%d %H:%M')
        except ValueError:
            return '历史记录'

    def review_completed(self):
        self.send('review', list(self.history_tree.selection()))

    def show_license(self):
        manager = self.license_manager
        info = manager.describe()
        if info.get('authorized'):
            lines = [
                info.get('message') or '本机已授权',
                '套餐：' + (info.get('plan') or '标准授权'),
                '到期：' + (info.get('expires') or '长期有效'),
            ]
            if info.get('mode') == 'online_lease':
                lines.append(f"设备：{info.get('bound_devices', 1)} / {info.get('max_devices', 1)} 台")
                if info.get('lease_until'):
                    lines.append('离线宽限至：' + info['lease_until'])
            lines.append('机器码：' + (info.get('machine_code') or ''))
            text = '\n'.join(lines)
        else:
            text = info.get('message') or '这台电脑尚未授权。'
        text += f'\n资料位置  {manager.path.parent}'
        messagebox.showinfo('本机授权信息', text, parent=self.root)

    def rebind_account(self):
        if self.busy or self.closing:
            return
        if messagebox.askyesno('核对旧版队列绑定',
                              '请先确认浏览器中是原账号，且本机队列确实属于此账号。\n\n继续后会备份旧绑定，保留任务和断点，再核验当前账号。仅用于修复旧版名称标识；不会放行已确认的其他账号。',
                              parent=self.root):
            self.send('account_rebind')

    @staticmethod
    def percent(value):
        return '未知' if value is None else f'{value:g}%'

    def poll(self):
        while True:
            try:
                event, payload = self.worker.events.get_nowait()
            except queue.Empty:
                break
            if event == 'closed' and self.closing:
                self.root.destroy()
                return
            if event == 'busy':
                self.set_busy(payload or self.closing)
            elif event == 'queue':
                self.render(payload)
            elif event == 'log':
                self.append_log(payload)
                self.status.set(payload.split('  ', 1)[-1])
            elif event == 'error':
                self.status.set(payload)
                if not self.closing:
                    messagebox.showwarning('任务已暂停', payload, parent=self.root)
            elif event == 'quiz_error':
                self.status.set(payload)
            elif event == 'observation':
                self.progress['value'] = payload['progress'] or 0
                self.status.set(f'{payload["title"]} · 平台已观看 {self.percent(payload["progress"])} · 实际 {payload["rate"]:g}×')
            elif event == 'task_progress':
                uid, percent = payload
                if self.tree.exists(uid):
                    self.tree.set(uid, 'progress', self.percent(percent))
            elif event in ('quiz', 'quiz_tasks'):
                from quiz_ui import render_event
                try:
                    render_event(self, event, payload)
                except tk.TclError:
                    self.status.set('答题列表显示失败，请重新读取。')
        if self.closing and not self.worker.is_alive():
            self._poll_job = None
            self.root.destroy()
            return
        try:
            if self.root.winfo_exists():
                self._poll_job = self.root.after(100, self.poll)
        except tk.TclError:
            self._poll_job = None

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.set_busy(True)
        self.worker.stop_event.set()
        self.worker.quit_event.set()
        self.worker.commands.put(('quit', None))
        self.status.set('正在保存并关闭本实例的专用浏览器…')


def _enable_dpi_awareness():
    try:
        import ctypes
        shcore = ctypes.windll.shcore
        try:
            shcore.SetProcessDpiAwareness(2)
        except OSError:
            shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def _run_tk_app(instance: int):
    _enable_dpi_awareness()
    root = tk.Tk()
    root.withdraw()
    from licensing import LicenseManager
    from local_data import LocalDataError
    from ui_theme import authorize_window, choose_local_data
    try:
        data_dir = choose_local_data(root, root_dir())
    except LocalDataError as exc:
        messagebox.showerror('无法打开本机资料', str(exc), parent=root)
        root.destroy()
        return
    if data_dir is None:
        root.destroy()
        return
    lock = InstanceLock(instance_dir(instance, data_dir))
    try:
        lock.acquire()
    except RuntimeError as exc:
        messagebox.showinfo('实例已打开', str(exc), parent=root)
        root.destroy()
        return
    try:
        root.deiconify()
        if not authorize_window(root, LicenseManager(root_dir(), data_dir=data_dir)):
            root.destroy()
            return
        App(root, instance, data_dir=data_dir)
        root.mainloop()
    finally:
        lock.release()


def main():
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Xiaoya.CourseHelper.0.3')
    except (AttributeError, OSError):
        pass
    parser = argparse.ArgumentParser()
    parser.add_argument('--instance', type=int, choices=range(1, 5), default=1)
    parser.add_argument('--self-check', action='store_true')
    parser.add_argument('--ui', choices=('web', 'tk'), default='web')
    parser.add_argument('--debug-ui', action='store_true')
    args = parser.parse_args()
    if args.self_check:
        from tempfile import TemporaryDirectory

        import playwright.sync_api
        import webview
        from credentials import _crypt
        assert _crypt(_crypt(b'packaged-self-check'), decrypt=True) == b'packaged-self-check'
        from licensing import asset_path
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        assert isinstance(serialization.load_pem_public_key(asset_path('license-public.pem').read_bytes()), Ed25519PublicKey)
        assert asset_path('app.ico').is_file()
        assert asset_path('app.svg').is_file()
        assert asset_path('quiz-reader.js').is_file()
        assert asset_path('distribution.json').is_file()
        for web_file in ('web/index.html', 'web/styles.css', 'web/app.js', 'web/brand.svg'):
            assert asset_path(web_file).is_file(), f'Missing {web_file}'
        from deepseek_client import AISettings
        from desktop_controller import DesktopController
        from desktop_server import LocalDesktopServer
        from local_data import LocalDataStore
        from quiz_workflow import QuizWorkflow
        from updater import is_newer_version
        assert is_newer_version('0.8.0', '0.7.6')
        AISettings('offline-packaged-self-check').validate()
        with TemporaryDirectory() as temporary:
            store = LocalDataStore(Path(temporary))
            data_dir = store.use_default()
            assert store.load() == data_dir
            isolated = instance_dir(1, data_dir) != instance_dir(2, data_dir)
        result = {'version': VERSION, 'instance': args.instance, 'data_isolated': isolated, 'ui_mode': 'webview2'}
        print(json.dumps(result))
        return
    if args.ui == 'web':
        try:
            from desktop_web import run_webview_app
        except ImportError:
            _run_tk_app(args.instance)
            return
        run_webview_app(args.instance, debug=args.debug_ui)
        return
    _run_tk_app(args.instance)


# Xiaoya compatibility bridge
from compatibility.xiaoya_improvements import install as _install_xiaoya
_install_xiaoya(globals())

if __name__ == '__main__':
    main()
