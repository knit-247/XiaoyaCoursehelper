"""Client-only tests for multi-school allowlist, open-access mode, and anonymous telemetry."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from desktop_controller import DesktopController
from local_data import LocalDataStore
from login import trusted_login_url
import models
from quiz_models import QuizError, paper_identity
from schools import (
    DEFAULT_SCHOOL,
    SchoolConfigError,
    SchoolConfigStore,
    list_schools,
    parse_school_profile,
    set_active_school,
)
from telemetry import TelemetryClient, classify_error
from worker import Worker


def _write_public_key(root: Path) -> Path:
    priv = Ed25519PrivateKey.generate()
    pub_path = root / 'public.pem'
    pub_path.write_bytes(priv.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ))
    return pub_path


class SchoolRegistryTests(unittest.TestCase):
    def tearDown(self):
        set_active_school(DEFAULT_SCHOOL)

    def test_builtin_school_and_dynamic_switching(self):
        schools = list_schools()
        self.assertGreaterEqual(len(schools), 1)
        self.assertEqual(schools[0].id, 'example')

        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / 'schools'
            sdir.mkdir()
            (sdir / 'whut.json').write_text(json.dumps({
                'schema': 1,
                'id': 'whut',
                'name': '示例理工大学',
                'short_name': '示例理工',
                'learning_host': 'demo.ai-augmented.com',
                'auth_host': 'infra.ai-augmented.com',
                'oauth_client_id': 'xy_client_demo',
                'oauth_school_id': '99999',
                'verified': False,
                'contributor': 'alice',
            }), encoding='utf-8')
            loaded = list_schools(sdir)
            self.assertEqual([s.id for s in loaded], ['whut'])

            profile = set_active_school('whut', schools_dir=sdir)
            self.assertEqual(profile.learning_host, 'demo.ai-augmented.com')
            self.assertTrue(models.valid_url('https://demo.ai-augmented.com/app/jx-web/mycourse'))
            self.assertFalse(models.valid_url('https://example.ai-augmented.com/app/jx-web/mycourse'))
            self.assertTrue(trusted_login_url(
                'https://infra.ai-augmented.com/app/auth/oauth2/login'
                '?client_id=xy_client_demo&school=99999'
                '&redirect_uri=https%3A%2F%2Fdemo.ai-augmented.com%2Fapi%2Fjw-starcmooc%2Fuser%2FauthorCallback'
            ))
            self.assertFalse(trusted_login_url(
                'https://infra.ai-augmented.com/app/auth/oauth2/login'
                '?client_id=xy_client_example&school=10000'
                '&redirect_uri=https%3A%2F%2Fexample.ai-augmented.com%2Fapi%2Fjw-starcmooc%2Fuser%2FauthorCallback'
            ))
            self.assertEqual(
                paper_identity('https://demo.ai-augmented.com/app/jx-web/course_paper/mycourse/1/2/3/4'),
                '/app/jx-web/course_paper/mycourse/1/2/3/4',
            )
            with self.assertRaises(QuizError):
                paper_identity('https://example.ai-augmented.com/app/jx-web/course_paper/mycourse/1/2/3/4')

            store = SchoolConfigStore(Path(tmp) / 'school.json')
            self.assertEqual(store.load_profile().id, 'whut')
            store.save_id('whut', schools_dir=sdir)
            self.assertEqual(store.load_id(), 'whut')
            self.assertEqual(store.load_profile(schools_dir=sdir).id, 'whut')

    def test_invalid_school_configs_rejected(self):
        with self.assertRaises(SchoolConfigError):
            parse_school_profile({'schema': 1, 'id': '../bad', 'name': 'Bad', 'learning_host': 'a.com',
                                  'auth_host': 'b.com', 'oauth_client_id': 'c', 'oauth_school_id': '1'})
        with self.assertRaises(SchoolConfigError):
            parse_school_profile({'schema': 1, 'id': 'demo', 'name': 'Bad', 'learning_host': 'http://a.com',
                                  'auth_host': 'b.com', 'oauth_client_id': 'c', 'oauth_school_id': '1'})


class TelemetryAndOpenModeClientTests(unittest.TestCase):
    def tearDown(self):
        set_active_school(DEFAULT_SCHOOL)

    def test_telemetry_local_state_opt_out_and_classify(self):
        self.assertEqual(classify_error('视频已结束，但平台尚未确认任务完成'), 'playback_stalled')
        self.assertEqual(classify_error('验证码错误或已过期'), 'login_challenge')

        with tempfile.TemporaryDirectory() as tmp:
            tel = TelemetryClient(Path(tmp) / 'client_data', telemetry_url='', feedback_url='')
            first_id = tel.install_id
            self.assertTrue(first_id.startswith('inst_'))
            tel.set_enabled(False)
            self.assertTrue(tel.send_heartbeat(events=[{'type': 'app_launch', 'count': 1}])['skipped'])
            self.assertNotEqual(tel.reset_install_id(), first_id)

    def test_open_mode_skips_license_wall_and_reuses_dir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        pub_path = _write_public_key(root)
        store = LocalDataStore(root / 'desk_open_local', machine_provider=lambda: 'A' * 24, public_key_path=pub_path)
        ctrl = DesktopController(
            instance=1,
            program_dir=root,
            local_store=store,
            worker_factory=lambda d: (lambda w: (setattr(w, 'start', Mock()), w)[1])(Worker(d)),
            auto_check_updates=False,
            auto_refresh_license=False,
            auto_send_telemetry=False,
            access_mode='open',
        )
        self.addCleanup(ctrl.shutdown)
        self.assertEqual(ctrl.stage, 'setup_data')
        self.assertTrue(ctrl.setup_use_default()['ok'])
        self.assertEqual(ctrl.stage, 'workspace')
        self.assertEqual(ctrl.get_license_info()['mode'], 'open')

        store_copy = LocalDataStore(root / 'desk_open_reuse', machine_provider=lambda: 'A' * 24, public_key_path=pub_path)
        self.assertEqual(store_copy.use_existing(ctrl.data_dir, require_license=False), ctrl.data_dir.resolve())


if __name__ == '__main__':
    unittest.main()
