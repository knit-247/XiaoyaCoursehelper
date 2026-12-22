"""Test the actual built entry, real Tk dialog and worker, in temporary data."""
import contextlib
import io
import json
import marshal
from pathlib import Path
import queue
import sys
import tempfile
from types import SimpleNamespace


def run(entry_path, report_path):
    namespace = {'__name__': 'xiaoya_frozen_check', '__file__': str(entry_path)}
    exec(marshal.loads(Path(entry_path).read_bytes()), namespace)
    import models
    from credentials import Credentials
    captured = io.StringIO()
    args = sys.argv[:]
    try:
        sys.argv = [sys.executable, '--self-check', '--instance', '1']
        with contextlib.redirect_stdout(captured): namespace['main']()
    finally:
        sys.argv = args
    self_check = json.loads(captured.getvalue())
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    completed, errors, saves = [], [], []
    with tempfile.TemporaryDirectory(prefix='xiaoya-ui-check-') as temporary:
        namespace['instance_dir'] = lambda number: Path(temporary) / f'instance-{number}'
        app = namespace['App'](root, 1)
        task = models.Task(title='合成课件.pptx', course='离线测试课程', kind='自主观看')
        site = SimpleNamespace(navigate=lambda url: None, page=SimpleNamespace(bring_to_front=lambda: None),
                               read_tasks=lambda: [task], account_key=lambda: 'offline-ui-account')
        app.worker.ensure_browser = lambda: site
        root.bind('<Destroy>', lambda event: completed.append('closed') if event.widget is root else None)
        def begin():
            try:
                app.send('login_read')
                dialogs = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
                assert len(dialogs) == 1 and not app.busy, 'Missing settings did not open a usable dialog'
                user_entry, password_entry, enabled, save, cancel = app._login_widgets
                user_entry.insert(0, 'offline-ui-user')
                password_entry.insert(0, 'offline-ui-password')
                enabled.set(True)
                save()
                stored = app.worker.credentials.load()
                assert stored.username == 'offline-ui-user' and stored.password == 'offline-ui-password'
                saves.append(True)
                root.after(100, check_ready)
            except Exception as error:
                errors.append(str(error))
                app.close()
        attempts = [0]
        def check_ready():
            attempts[0] += 1
            if app.rows and not app.busy:
                try:
                    assert app.tree.selection() == (task.uid,), 'Read queue did not automatically select pending video'
                    assert app.worker.queue.account_key == 'offline-ui-account'
                    assert len(app.worker.queue.tasks) == 1 and not app.worker.queue.tasks[0].done
                    assert app.worker.queue.tasks[0].playable, 'Non-video self-viewing not selectable'
                    app.rate.set('4')
                    app.experimental.set(False)
                    dispatched = []
                    original_send = app.send
                    app.send = lambda command, payload=None: dispatched.append((command, payload))
                    try: app.start_selected()
                    finally: app.send = original_send
                    assert dispatched == [('run', ([task.uid], 4.0, False, False))], dispatched
                    completed.append('queue_ready')
                except Exception as error: errors.append(str(error))
                app.close()
            elif attempts[0] > 50:
                errors.append('Timed out waiting for one-click read after settings save')
                app.close()
            else:
                root.after(100, check_ready)
        root.after(150, begin)
        root.after(12000, root.quit)
        root.mainloop()
        app.worker.quit_event.set()
        app.worker.stop_event.set()
        app.worker.commands.put(('quit', None))
        app.worker.join(3)
        assert not errors, errors
        assert saves and 'queue_ready' in completed and 'closed' in completed, completed
        assert not app.worker.is_alive(), 'Worker did not shut down'
    result = {'version': models.VERSION, 'frozen_self_check': self_check,
              'real_tk_login_settings': 'passed', 'save_then_continue_read': 'passed',
              'pending_selection': 'passed', 'worker_and_ui_shutdown': 'passed',
              'nonvideo_queue_selection': 'passed', 'four_times_without_checkbox': 'passed',
              'login_dialog_save_and_readback': 'passed',
              'data_scope': 'temporary_synthetic_data_only'}
    Path(report_path).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
