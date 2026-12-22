import hashlib
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import unittest
from unittest.mock import Mock

from browser_adapter import AccountNotReady, LoginBlocked, SiteAdapter, Stopped
from account_identity import IdentityObserver
from models import Task
from worker import Worker


def legacy(name):
    return hashlib.sha256(name.encode()).hexdigest()


class Name:
    def __init__(self, values):
        self.values = list(values)
        self.index = 0

    def count(self): return 1
    def is_visible(self): return True
    def inner_text(self):
        value = self.values[min(self.index, len(self.values) - 1)]
        self.index += 1
        return value


def site(names, identity=''):
    adapter = SiteAdapter.__new__(SiteAdapter)
    name = Name(names)
    adapter.page = SimpleNamespace(locator=lambda _: name, is_closed=lambda: False)
    adapter.context = SimpleNamespace()
    adapter.stop = threading.Event()
    adapter.emit = lambda _: None
    adapter.wait = lambda _: None
    adapter._identity = SimpleNamespace(key=identity)
    return adapter


class AccountIdentityTests(unittest.TestCase):
    def check(self, names):
        with tempfile.TemporaryDirectory() as d:
            worker = Worker(Path(d))
            worker.queue.account_key = legacy('张三')
            worker.check_account(site(names))
            self.assertEqual(worker.queue.account_key, legacy('张三'))

    def test_zero_width_name_variant_keeps_same_queue(self):
        self.check(['张\u200b三'])

    def test_loading_placeholder_does_not_bind_or_interrupt_same_account(self):
        self.check(['加载中', '张三', '张三'])

    def test_existing_queue_upgrades_to_stable_id_without_losing_progress(self):
        with tempfile.TemporaryDirectory() as d:
            worker = Worker(Path(d))
            worker.queue.account_key = legacy('张三')
            task = Task('视频.mp4', '课程', kind='自主观看', progress=46)
            worker.queue.tasks = [task]
            worker.queue.current_id = task.uid
            worker.check_account(site(['张\u200b三'], 'uid:stable-id'))
            self.assertEqual(worker.queue.account_key, 'uid:stable-id')
            self.assertEqual(worker.queue.current_id, task.uid)
            self.assertEqual(task.progress, 46)

    def test_stable_identity_survives_display_name_change(self):
        adapter = site(['张三（欢迎）'], 'uid:stable-id')
        self.assertEqual(adapter.verify_account('uid:stable-id'), 'uid:stable-id')

    def test_different_stable_identity_still_blocks(self):
        adapter = site(['张三'], 'uid:other-person')
        with self.assertRaises(LoginBlocked):
            adapter.verify_account('uid:stable-id')

    def test_missing_server_identity_is_temporary_not_wrong_account(self):
        with self.assertRaises(AccountNotReady):
            site(['张三']).verify_account('uid:stable-id')

    def test_observer_reads_only_identity_from_normal_trusted_response(self):
        context = Mock()
        observer = IdentityObserver(context)
        response = SimpleNamespace(url='https://auth.ai-augmented.com/api/oauth2/info',
                                   request=SimpleNamespace(method='GET'), status=200, ok=True,
                                   json=lambda: {'success': True, 'data': {'info': {'id': 'fixture-id', 'token': 'fixture-secret'}}})
        observer.response(response)
        self.assertTrue(observer.key.startswith('uid:'))
        self.assertNotIn('fixture-id', observer.key)
        self.assertNotIn('fixture-secret', repr(vars(observer)))
        before = observer.key
        response.url = 'https://fake.ai-augmented.com.evil.test/oauth2/info'
        response.json = lambda: {'success': True, 'data': {'info': {'id': 'other'}}}
        observer.response(response)
        self.assertEqual(observer.key, before)


class SameTaskRecoveryTests(unittest.TestCase):
    def test_explicit_legacy_rebind_backs_up_and_preserves_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            worker = Worker(Path(d))
            task = Task('视频.mp4', '课程', kind='自主观看', progress=58)
            worker.queue.tasks = [task]
            worker.queue.current_id = task.uid
            worker.queue.account_key = legacy('旧版带格式的显示名')
            adapter = Mock()
            adapter.account_key.return_value = 'uid:stable-id'
            worker.ensure_browser = lambda: adapter
            worker.handle('account_rebind', None)
            self.assertEqual(worker.queue.current_id, task.uid)
            self.assertEqual(task.progress, 58)
            self.assertEqual(worker.queue.account_key, 'uid:stable-id')
            self.assertEqual(len(list(Path(d).glob('queue-before-rebind-*.json'))), 1)

    def test_explicit_rebind_cannot_override_known_other_server_identity(self):
        with tempfile.TemporaryDirectory() as d:
            worker = Worker(Path(d))
            worker.queue.account_key = 'uid:original-person'
            adapter = Mock()
            adapter.account_key.return_value = 'uid:other-person'
            worker.ensure_browser = lambda: adapter
            with self.assertRaises(LoginBlocked):
                worker.handle('account_rebind', None)
            self.assertEqual(worker.queue.account_key, 'uid:original-person')

    def test_temporary_identity_error_retries_original_selection_with_progress(self):
        with tempfile.TemporaryDirectory() as d:
            worker = Worker(Path(d))
            task = Task('视频.mp4', '课程', kind='自主观看', progress=58)
            worker.queue.tasks = [task]
            worker.queue.current_id = task.uid
            payload = ([task.uid], 4, False, False)
            worker.handle = Mock(side_effect=[AccountNotReady('fixture loading'), None])
            worker.execute_with_recovery('run', payload)
            self.assertEqual(worker.handle.call_count, 2)
            self.assertEqual(worker.handle.call_args.args, ('run', payload))
            self.assertEqual(worker.queue.current_id, task.uid)
            self.assertEqual(task.progress, 58)

    def test_recovery_is_bounded_and_true_mismatch_is_not_retried(self):
        with tempfile.TemporaryDirectory() as d:
            worker = Worker(Path(d))
            worker.handle = Mock(side_effect=AccountNotReady('fixture loading'))
            with self.assertRaises(AccountNotReady):
                worker.execute_with_recovery('run', ())
            self.assertEqual(worker.handle.call_count, 3)
            worker.handle = Mock(side_effect=LoginBlocked('fixture different user'))
            with self.assertRaises(LoginBlocked):
                worker.execute_with_recovery('run', ())
            self.assertEqual(worker.handle.call_count, 1)

    def test_stop_prevents_retry(self):
        with tempfile.TemporaryDirectory() as d:
            worker = Worker(Path(d))
            worker.handle = Mock(side_effect=AccountNotReady('fixture loading'))
            worker.stop_event.set()
            with self.assertRaises(Stopped):
                worker.execute_with_recovery('run', ())
            self.assertEqual(worker.handle.call_count, 1)


if __name__ == '__main__':
    unittest.main()
