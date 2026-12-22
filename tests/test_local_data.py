"""Same-computer workspace selection with temporary synthetic authorizations."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from licensing import LicenseError, LicenseManager, issue_license
from local_data import LocalDataError, LocalDataStore


MACHINE = 'A' * 24
OTHER_MACHINE = 'B' * 24


class LocalDataTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.base = self.root / '本机设置'
        self.key = Ed25519PrivateKey.generate()
        self.pub = self.root / 'public.pem'
        self.pub.write_bytes(self.key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        self.selector = self.store()

    def store(self, machine=MACHINE):
        return LocalDataStore(self.base, machine_provider=lambda: machine, public_key_path=self.pub)

    def source(self, name='旧发布版', *, machine=MACHINE, expires=''):
        source = self.root / name
        data = source / 'data'
        data.mkdir(parents=True)
        (data / 'authorization.lic').write_text(issue_license(self.key, machine, expires=expires), encoding='utf-8')
        return source, data

    def test_new_release_reopens_original_data_without_rewriting_it(self):
        source, data = self.source()
        profile = data / 'instance-1' / 'browser'
        profile.mkdir(parents=True)
        fixture = profile / 'synthetic-marker'
        fixture.write_text('profile sentinel', encoding='utf-8')
        license_path = data / 'authorization.lic'
        before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in (license_path, fixture)}

        self.assertIsNone(self.selector.load())
        self.assertEqual(self.selector.use_existing(source), data)
        self.assertEqual(self.selector.use_existing(data), data)
        remembered = self.store().load()
        self.assertEqual(remembered, data)
        manager = LicenseManager(self.root / '新发布版', self.pub, lambda: MACHINE, data_dir=remembered)
        self.assertEqual(manager.require()['machine'], MACHINE)
        self.assertEqual({p: (p.stat().st_mtime_ns, p.read_bytes()) for p in before}, before)
        self.assertNotIn(str(data).encode(), self.selector.path.read_bytes())

    def test_foreign_license_and_foreign_or_corrupt_pointer_are_rejected(self):
        source, _ = self.source(machine=OTHER_MACHINE)
        with self.assertRaisesRegex(LocalDataError, '另一台电脑'):
            self.selector.use_existing(source)
        self.assertIsNone(self.selector.load())

        self.selector.use_default()
        with self.assertRaisesRegex(LocalDataError, '本机'):
            self.store(OTHER_MACHINE).load()
        self.selector.path.write_bytes(b'synthetic corruption')
        with self.assertRaisesRegex(LocalDataError, '读取'):
            self.selector.load()

    def test_missing_remembered_data_is_not_treated_as_first_start(self):
        data = self.selector.use_default()
        data.rmdir()
        with self.assertRaisesRegex(LocalDataError, '目录'):
            self.store().load()
        self.assertFalse(data.exists())

    def test_extraction_directory_can_itself_be_named_data(self):
        source, data = self.source(name='data')
        self.assertEqual(self.selector.use_existing(source), data)

    def test_expired_local_license_can_locate_data_but_remains_expired(self):
        with patch('licensing.datetime') as clock:
            clock.now.return_value = datetime(2020, 1, 1, tzinfo=timezone.utc)
            source, data = self.source(expires='2020-02-01')
        self.assertEqual(self.selector.use_existing(source), data)
        with self.assertRaisesRegex(LicenseError, '已到期'):
            LicenseManager(source, self.pub, lambda: MACHINE, data_dir=data).require()

    def test_unverified_nonempty_default_is_preserved_without_claiming_it(self):
        data = self.base / 'data'
        data.mkdir(parents=True)
        synthetic = data / 'fixture.txt'
        synthetic.write_text('another workspace', encoding='utf-8')
        with self.assertRaises(LocalDataError):
            self.selector.use_default()
        self.assertEqual(synthetic.read_text(encoding='utf-8'), 'another workspace')
        self.assertIsNone(self.selector.load())

    def test_two_first_start_choices_cannot_replace_each_other(self):
        _, original = self.source()
        gate = threading.Barrier(2)

        def choose(existing):
            selection = self.store()
            gate.wait(timeout=5)
            try:
                return selection.use_existing(original) if existing else selection.use_default()
            except LocalDataError:
                return None

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(choose, (True, False)))
        winners = [result for result in results if result is not None]
        self.assertEqual(len(winners), 1)
        self.assertEqual(self.selector.load(), winners[0])
        if winners[0] == original:
            self.assertEqual(self.selector.use_existing(original), original)
            with self.assertRaises(LocalDataError):
                self.selector.use_default()
        else:
            self.assertEqual(self.selector.use_default(), winners[0])
            with self.assertRaises(LocalDataError):
                self.selector.use_existing(original)


if __name__ == '__main__':
    unittest.main()
