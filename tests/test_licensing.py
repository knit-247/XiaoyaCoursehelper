from datetime import date
from pathlib import Path
import tempfile
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from licensing import (LicenseError, LicenseManager, ensure_owner_keys, issue_license,
                       machine_code, verify_license)

MACHINE = 'XYA-ABCD-1234-ABCD-1234-ABCD-1234'
OTHER = 'XYA-0000-0000-0000-0000-0000-0000'


class LicenseTests(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()

    def test_valid_license_is_bound_to_one_computer(self):
        code = issue_license(self.key, MACHINE, '合成测试')
        self.assertEqual(verify_license(code, self.key.public_key(), MACHINE)['name'], '合成测试')
        with self.assertRaisesRegex(LicenseError, '另一台电脑'):
            verify_license(code, self.key.public_key(), OTHER)

    def test_modified_or_other_issuer_license_is_rejected(self):
        code = issue_license(self.key, MACHINE)
        prefix, payload, signature = code.split('.')
        altered = prefix + '.' + ('A' if payload[0] != 'A' else 'B') + payload[1:] + '.' + signature
        with self.assertRaises(LicenseError):
            verify_license(altered, self.key.public_key(), MACHINE)
        with self.assertRaises(LicenseError):
            verify_license(code, Ed25519PrivateKey.generate().public_key(), MACHINE)

    def test_expiry_and_permanent_authorization(self):
        code = issue_license(self.key, MACHINE, expires='2099-01-02')
        self.assertTrue(verify_license(code, self.key.public_key(), MACHINE, today=date(2099, 1, 2)))
        with self.assertRaisesRegex(LicenseError, '到期'):
            verify_license(code, self.key.public_key(), MACHINE, today=date(2099, 1, 3))
        self.assertTrue(verify_license(issue_license(self.key, MACHINE), self.key.public_key(), MACHINE, today=date(2199, 1, 1)))

    def test_activation_persists_only_after_verification_and_copy_does_not_unlock(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            public = root / 'public.pem'
            public.write_bytes(self.key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
            manager = LicenseManager(root, public, lambda: MACHINE)
            with self.assertRaises(LicenseError):
                manager.require()
            with self.assertRaises(LicenseError):
                manager.activate('invalid')
            self.assertFalse(manager.path.exists())
            manager.activate(issue_license(self.key, MACHINE))
            self.assertTrue(manager.require())
            with self.assertRaises(LicenseError):
                LicenseManager(root, public, lambda: OTHER).require()

    def test_signing_key_is_preserved_and_missing_key_never_silently_rotates(self):
        with tempfile.TemporaryDirectory() as d:
            private, public = Path(d) / 'owner/private.pem', Path(d) / 'assets/public.pem'
            ensure_owner_keys(private, public)
            old = private.read_bytes()
            ensure_owner_keys(private, public)
            self.assertEqual(private.read_bytes(), old)
            private.unlink()
            with self.assertRaisesRegex(LicenseError, '丢失'):
                ensure_owner_keys(private, public)

    def test_actual_machine_code_is_stable_and_has_no_raw_guid(self):
        value = machine_code()
        self.assertEqual(value, machine_code())
        self.assertRegex(value, r'^XYA-(?:[0-9A-F]{4}-){5}[0-9A-F]{4}$')


if __name__ == '__main__':
    unittest.main()
