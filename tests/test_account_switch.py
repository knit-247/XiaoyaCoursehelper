from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from browser_adapter import NeedsAttention
from credentials import CredentialError, Credentials
from licensing import LicenseError
from models import QueueStore, Task, TaskQueue
from worker import Worker


class AccountSwitchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.worker = Worker(self.directory)
        self.old_task = Task('原账号.mp4', '原课程', kind='自主观看')
        self.worker.queue = TaskQueue([self.old_task], self.old_task.uid, 'old-account')
        self.worker.publish()
        self.worker.credentials.save(Credentials('old-user', 'fixture-old-password'))
        (self.directory / 'browser').mkdir()
        (self.directory / 'browser' / 'fixture-session').write_text('old session')

    def new_site(self):
        site = Mock()
        site.account_key.return_value = 'new-account'
        site.read_tasks.return_value = [Task('新账号.mp4', '新课程', kind='自主观看')]
        site.read_completable_tasks.return_value = site.read_tasks.return_value
        self.worker.ensure_browser = lambda: site
        return site

    def test_changed_credentials_alone_reproduces_queue_mismatch(self):
        self.worker.credentials.save(Credentials('new-user', 'fixture-new-password'))
        self.new_site()
        with self.assertRaisesRegex(NeedsAttention, '保存的队列不一致'):
            self.worker.handle('read', None)
        self.assertEqual(self.worker.queue.account_key, 'old-account')
        self.assertEqual(self.worker.queue.tasks, [self.old_task])

    def test_explicit_switch_then_read_new_account_archives_old_data(self):
        context = Mock()
        self.worker.context = context
        self.worker.adapter = Mock()
        self.worker.handle('switch_account', Credentials('new-user', 'fixture-new-password'))
        self.new_site()
        self.worker.handle('read', None)
        context.close.assert_called_once()
        self.assertIsNone(self.worker.context)
        self.assertIsNone(self.worker.adapter)
        self.assertEqual(self.worker.store.load().account_key, 'new-account')
        self.assertEqual(self.worker.credentials.load().username, 'new-user')
        backups = list((self.directory / 'account-backups').iterdir())
        self.assertEqual(len(backups), 1)
        backup = backups[0]
        old = QueueStore(backup / 'queue.json').load()
        self.assertEqual(old.account_key, 'old-account')
        self.assertEqual(old.current_id, self.old_task.uid)
        self.assertEqual(old.tasks[0].uid, self.old_task.uid)
        self.assertTrue((backup / 'login.dat').exists())
        self.assertEqual((backup / 'browser' / 'fixture-session').read_text(), 'old session')
        self.assertFalse((self.directory / 'browser').exists())
        self.assertEqual(self.worker.queue.account_key, 'new-account')
        self.assertEqual([t.title for t in self.worker.queue.tasks], ['新账号.mp4'])
        log = (self.directory / 'run.log').read_text(encoding='utf-8')
        self.assertNotIn('fixture-new-password', log)
        self.assertNotIn('new-user', log)

    def assert_old_data_preserved(self):
        self.assertEqual(self.worker.queue.account_key, 'old-account')
        self.assertEqual(self.worker.store.load().account_key, 'old-account')
        self.assertEqual(self.worker.credentials.load().username, 'old-user')
        self.assertEqual((self.directory / 'browser' / 'fixture-session').read_text(), 'old session')

    def test_browser_close_failure_preserves_old_workspace(self):
        self.worker.context = Mock()
        self.worker.context.close.side_effect = RuntimeError('fixture private failure')
        with self.assertRaisesRegex(NeedsAttention, '未能关闭'):
            self.worker.handle('switch_account', Credentials('new-user', 'fixture-password'))
        self.assert_old_data_preserved()

    def test_locked_profile_rolls_back_queue_and_credentials(self):
        original = Path.replace

        def replace(path, target):
            if path == self.directory / 'browser':
                raise PermissionError('fixture profile still locked')
            return original(path, target)

        with patch.object(Path, 'replace', replace):
            with self.assertRaisesRegex(RuntimeError, '原资料已恢复'):
                self.worker.handle('switch_account', Credentials('new-user', 'fixture-password'))
        self.assert_old_data_preserved()

    def test_install_failure_restores_all_old_files(self):
        original = Path.replace

        def replace(path, target):
            if path.name == 'queue.json' and path.parent.name.startswith('.account-switch-'):
                raise PermissionError('fixture destination failure')
            return original(path, target)

        with patch.object(Path, 'replace', replace):
            with self.assertRaisesRegex(RuntimeError, '原资料已恢复'):
                self.worker.handle('switch_account', Credentials('new-user', 'fixture-password'))
        self.assert_old_data_preserved()

    def test_invalid_credentials_do_not_close_browser(self):
        context = self.worker.context = Mock()
        with self.assertRaises(CredentialError):
            self.worker.handle('switch_account', Credentials('', ''))
        context.close.assert_not_called()
        self.assert_old_data_preserved()

    def test_incomplete_switch_blocks_startup_and_preserves_files(self):
        (self.directory / 'account-switch.pending').write_text('fixture-backup')
        before = self.worker.store.path.read_bytes()
        self.worker.queue = TaskQueue()
        self.worker.publish()
        self.assertEqual(self.worker.store.path.read_bytes(), before)
        self.worker.run()
        errors = []
        while not self.worker.events.empty():
            event, payload = self.worker.events.get_nowait()
            if event == 'error':
                errors.append(payload)
        self.assertTrue(any('上次账号切换未完成' in error for error in errors))
        self.assertEqual(self.worker.store.path.read_bytes(), before)

    def test_failed_rollback_blocks_further_writes_and_retains_backup(self):
        original = Path.replace

        def replace(path, target):
            if (path == self.directory / 'browser'
                    or path.name == 'queue.json' and path.parent.parent.name == 'account-backups'):
                raise PermissionError('fixture locked source or rollback')
            return original(path, target)

        with patch.object(Path, 'replace', replace):
            with self.assertRaisesRegex(RuntimeError, '从备份恢复'):
                self.worker.handle('switch_account', Credentials('new-user', 'fixture-password'))
        self.assertTrue((self.directory / 'account-switch.pending').exists())
        backup = next((self.directory / 'account-backups').iterdir())
        self.assertEqual(QueueStore(backup / 'queue.json').load().account_key, 'old-account')
        self.worker.publish()
        self.assertFalse(self.worker.store.path.exists())
        with self.assertRaisesRegex(NeedsAttention, '上次账号切换未完成'):
            self.worker.handle('read', None)

    def test_switch_requires_authorization_before_writes(self):
        self.worker.authorize = Mock(side_effect=LicenseError('fixture unauthorized'))
        with self.assertRaises(LicenseError):
            self.worker.handle('switch_account', Credentials('new-user', 'fixture-password'))
        self.assert_old_data_preserved()

    def test_switch_preserves_completed_history_and_other_instances(self):
        self.worker.queue.mark_done(self.old_task, 'fixture platform completion')
        self.old_task.completed_at = self.old_task.exit_verified_at = '2026-10-29T00:00:00+00:00'
        other = self.directory / 'other-instance'
        other.mkdir()
        marker = other / 'queue.json'
        marker.write_text('fixture independent queue')
        self.worker.handle('switch_account', Credentials('new-user', 'fixture-password'))
        backup = next((self.directory / 'account-backups').iterdir())
        task = QueueStore(backup / 'queue.json').load().tasks[0]
        self.assertTrue(task.done)
        self.assertEqual(task.completed_at, self.old_task.completed_at)
        self.assertEqual(marker.read_text(), 'fixture independent queue')
        self.assertEqual(self.worker.queue.tasks, [])
        self.assertEqual(self.worker.queue.account_key, '')


class SourceAccountSwitchTests(AccountSwitchTests):
    @classmethod
    def setUpClass(cls):
        from compatibility.xiaoya_improvements import install
        install()

    def test_explicit_switch_logs_in_then_reads_new_queue(self):
        self.new_site()
        self.worker.handle('switch_login_read', Credentials('new-user', 'fixture-password'))
        self.assertEqual(self.worker.queue.account_key, 'new-account')
        self.assertEqual([t.title for t in self.worker.queue.tasks], ['新账号.mp4'])
        self.assertTrue((self.directory / 'account-backups').is_dir())


if __name__ == '__main__':
    unittest.main()
