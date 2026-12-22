from pathlib import Path
import tempfile
import unittest

from credentials import CredentialError, Credentials, CredentialStore


class CredentialTests(unittest.TestCase):
    def test_dpapi_roundtrip_is_not_plaintext_and_instances_are_separate(self):
        with tempfile.TemporaryDirectory() as d:
            a = CredentialStore(Path(d) / 'one' / 'login.dat')
            b = CredentialStore(Path(d) / 'two' / 'login.dat')
            secret = Credentials('fixture-account', 'fixture-password-加密检查')
            a.save(secret)
            self.assertNotIn(secret.password.encode('utf-8'), a.path.read_bytes())
            self.assertNotIn(secret.username.encode('utf-8'), a.path.read_bytes())
            self.assertEqual(a.load(), secret)
            self.assertIsNone(b.load())
            a.save(Credentials(secret.username, secret.password, False))
            self.assertFalse(a.load().enabled)
            a.clear()
            self.assertIsNone(a.load())
            self.assertNotIn(secret.password, repr(secret))

    def test_corrupt_credentials_raise_safe_error_and_can_be_replaced(self):
        with tempfile.TemporaryDirectory() as d:
            store = CredentialStore(Path(d) / 'login.dat')
            store.path.write_text('fixture-private-corrupt-value', encoding='utf-8')
            with self.assertRaises(CredentialError) as result:
                store.load()
            self.assertNotIn('fixture-private-corrupt-value', str(result.exception))
            store.save(Credentials('test', 'test'))
            self.assertTrue(store.load().enabled)


if __name__ == '__main__':
    unittest.main()
