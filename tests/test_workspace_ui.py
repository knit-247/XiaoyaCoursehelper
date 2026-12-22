"""Exercise the layout and action routing with hidden Tk widgets."""
from dataclasses import asdict
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

from app import App, main
from models import Task
from worker import Worker


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.worker = Worker(Path(temp.name) / 'instance-1')
        with patch('app.Worker', return_value=self.worker), patch.object(Worker, 'start'):
            self.app = App(self.root, 1, data_dir=Path(temp.name))

    def render_queue(self):
        pending = Task('待学内容.mp4', '合成课程', kind='自主观看')
        history = Task('已学内容.mp4', '合成课程', kind='自主观看', state='已完成', evidence='合成平台记录')
        rows = [dict(asdict(task), uid=task.uid, playable=task.playable, done=task.done) for task in (pending, history)]
        self.app.render({'tasks': rows, 'current_id': pending.uid})
        return pending, history

    def test_sidebar_switches_workspaces_and_preserves_queue_selection(self):
        pending, history = self.render_queue()
        self.app.tree.selection_set(pending.uid)
        self.assertEqual(self.app.active_page, 'pending')
        self.app.nav_buttons['history'].invoke()
        self.assertEqual(self.app.page_heading.get(), '已完成')
        self.assertEqual(self.app.nav_labels['history'].get(), '已完成  1')
        self.assertEqual(self.app.history_tree.get_children(), (history.uid,))
        self.assertEqual(self.app.pages['pending'].winfo_manager(), '')
        self.app.nav_buttons['quiz'].invoke()
        self.assertEqual(self.app.active_page, 'quiz')
        self.app.nav_buttons['pending'].invoke()
        self.assertEqual(self.app.tree.selection(), (pending.uid,))
        self.assertTrue(self.worker.commands.empty())

    def test_queue_actions_still_route_to_worker_after_relayout(self):
        pending, _ = self.render_queue()
        self.app.tree.selection_set(pending.uid)
        button = next(button for button in self.app.buttons if str(button.cget('text')) == '从所选处继续')
        button.invoke()
        self.assertEqual(self.worker.commands.get_nowait(), ('run', ([pending.uid], 4.0, False, False)))
        self.assertNotIn('上移', [str(button.cget('text')) for button in self.app.buttons])
        self.assertNotIn('下移', [str(button.cget('text')) for button in self.app.buttons])
        self.assertNotIn('arrow', str(ttk.Style(self.root).layout('Workspace.Vertical.TScrollbar')).lower())

    def test_worker_and_license_info_use_selected_data_directory(self):
        expected = self.worker.data_dir.parent / 'authorization.lic'
        self.assertEqual(self.worker.authorize.__self__.path, expected)
        with patch('app.messagebox.showinfo') as info:
            self.app.show_license()
        self.assertIn(str(expected.parent), info.call_args.args[1])


class StartupDataTests(unittest.TestCase):
    def test_default_startup_launches_modern_webview_desktop_shell(self):
        with patch.object(sys, 'argv', ['app.py', '--instance', '2']), \
                patch('desktop_web.run_webview_app') as run_web:
            main()
        run_web.assert_called_once_with(2, debug=False)

    def test_tk_fallback_passes_one_shared_root_to_the_lock_authorization_and_app(self):
        selected = Path(tempfile.gettempdir()) / 'xiaoya-startup-fixture'
        with patch.object(sys, 'argv', ['app.py', '--ui', 'tk', '--instance', '2']), \
                patch('app.tk.Tk') as tkinter, \
                patch('ui_theme.choose_local_data', return_value=selected), \
                patch('ui_theme.authorize_window', return_value=True) as authorize, \
                patch('app.InstanceLock') as lock, patch('app.App') as app:
            main()

        lock.assert_called_once_with(selected / 'instance-2')
        lock.return_value.acquire.assert_called_once_with()
        lock.return_value.release.assert_called_once_with()
        self.assertEqual(authorize.call_args.args[1].path, selected / 'authorization.lic')
        app.assert_called_once_with(tkinter.return_value, 2, data_dir=selected)


if __name__ == '__main__':
    unittest.main()
