"""Hidden test widgets only; no desktop inspection or screen capture."""
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from app import App
from credentials import Credentials
from worker import Worker


class LoginSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.worker = Worker(Path(self.temp.name))
        self.worker.credentials.save(Credentials('fixture-old', 'fixture-old-password'))
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        with patch('app.Worker', return_value=self.worker), patch.object(Worker, 'start'):
            self.app = App(self.root, 1)
        self.app.busy = False
        self.app.send = Mock()
        self.dialog = self.app.login_settings()
        self.dialog.withdraw()
        self.user, self.password, _, self.save, self.cancel = self.app._login_widgets

    def fill(self, username, password):
        self.user.delete(0, 'end')
        self.user.insert(0, username)
        self.password.delete(0, 'end')
        self.password.insert(0, password)

    def test_saving_different_username_requires_explicit_switch(self):
        self.fill('fixture-new', 'fixture-new-password')
        self.save()
        self.assertEqual(self.worker.credentials.load().username, 'fixture-old')
        self.app.send.assert_not_called()
        self.assertTrue(self.dialog.winfo_exists())

    def test_same_username_password_update_keeps_existing_queue(self):
        self.fill('fixture-old', 'fixture-updated-password')
        self.worker.queue.account_key = 'old-account'
        self.save()
        self.assertEqual(self.worker.credentials.load().password, 'fixture-updated-password')
        self.assertEqual(self.worker.queue.account_key, 'old-account')
        self.app.send.assert_not_called()

    def test_switch_button_dispatches_to_worker_without_overwriting_old_credentials(self):
        self.fill('fixture-new', 'fixture-new-password')

        def find(widget):
            for child in widget.winfo_children():
                try:
                    if child.cget('text') == '切换账号并登录':
                        return child
                except tk.TclError:
                    pass
                match = find(child)
                if match is not None:
                    return match

        button = find(self.dialog)
        self.assertIsNotNone(button)
        button.invoke()
        self.app.send.assert_called_once_with('switch_login_read', Credentials('fixture-new', 'fixture-new-password'))
        self.assertEqual(self.worker.credentials.load().username, 'fixture-old')


if __name__ == '__main__':
    unittest.main()
