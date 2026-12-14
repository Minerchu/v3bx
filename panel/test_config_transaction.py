"""Offline tests; no external command or real configuration is used."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

if __package__:
    from . import panel as p
else:
    import panel as p


class ConfigTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name)
        self.store = p.Store()
        env = patch.multiple(
            p, PANEL_DIR=root, BACKUP_DIR=root / 'backups',
            V2BX_CONFIG=root / 'one/config.json', SINGBOX_CONFIG=root / 'two/config.json',
            SING_ORIGIN=root / 'one/sing_origin.json', SINGBOX_BIN=str(root / 'bin'),
            store=self.store, run=Mock(side_effect=AssertionError('unexpected command')),
            svc_status=Mock(return_value={}), svc_active=Mock(return_value='active'),
            wait_stable=Mock(return_value=True), svc_restart=Mock(return_value=(0, '')),
            get_logs=Mock(return_value=''), singbox_installed=Mock(return_value=True),
            ipv6_enabled=Mock(return_value=False), sync_port_hop=Mock(return_value=[]),
            merge_creds=Mock(), listen_ports=Mock(return_value={}))
        env.start()
        self.addCleanup(env.stop)
        self.paths = [p.SING_ORIGIN, p.V2BX_CONFIG, p.SINGBOX_CONFIG]
        for path in self.paths:
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b'{"old":true}')
        self.store.build_v2bx = Mock(return_value={'new': 1})
        self.store.build_singbox = Mock(return_value={'new': 2})

    def deploy(self, target='all'):
        return self.store.apply([], {'apiHost': 'https://test.invalid', 'apiKey': 'test'}, target)

    def post(self, route, **body):
        handler = Mock()
        handler._authed.return_value = True
        handler._body.return_value = body
        handler._json.side_effect = lambda obj: obj
        handler._err.side_effect = lambda error, code: {'error': error, 'code': code}
        return p.Handler._api_post(handler, '/api/' + route)

    def test_old_source_and_same_second(self):
        old = time.time() - 35 * 86400
        os.utime(p.V2BX_CONFIG, (old, old))
        self.assertTrue(self.deploy('v2bx')['ok'])
        second = p.backup_file(p.V2BX_CONFIG, 'v2bx')
        items = [b for b in p.list_backups() if b['kind'] == 'v2bx']
        self.assertEqual(len(items), 2)
        first, = [b for b in items if b['name'] != second.name]
        self.assertEqual((p.BACKUP_DIR / first['name']).read_bytes(), b'{"old":true}')

    def test_origin_and_prerollback_types(self):
        for key in ['singorigin', 'singbox', 'v2bx']:
            path, svc = p.config_targets()[key]
            p.ensure_dirs()
            src = p.BACKUP_DIR / (path.name + '.' + key + '.20260601-010101.bak')
            src.write_bytes(b'{"snapshot":true}')
            os.utime(src, (1, 1))
            result = self.post('rollback', name=src.name)
            self.assertTrue(result['ok'])
            self.assertTrue(src.exists())
            self.assertEqual(path.read_bytes(), src.read_bytes())
            self.assertEqual(result['service'], svc)
            self.assertEqual(p.backup_kind(result['current_backup']), key)
            self.assertTrue(self.post('rollback', name=result['current_backup'])['ok'])
            self.assertEqual(path.read_bytes(), b'{"old":true}')

    def test_ambiguous_legacy_backup(self):
        name = 'config.json.prerollback.20260601-010101.bak'
        p.ensure_dirs()
        (p.BACKUP_DIR / name).write_text('{}')
        self.assertFalse(p.list_backups()[0]['restorable'])
        self.assertEqual(self.post('rollback', name=name)['code'], 400)
        p.svc_restart.assert_not_called()

    def test_failed_check_never_publishes_template(self):
        Path(p.SINGBOX_BIN).touch()
        p.run.side_effect = [(1, 'error')]
        self.assertEqual(self.deploy()['stage'], 'singbox-check')
        self.assertEqual(set(self.root.rglob('*.json')), set(self.paths))
        for path in self.paths:
            self.assertEqual(path.read_bytes(), b'{"old":true}')
        p.svc_restart.assert_not_called()

    def test_second_replace_fails(self):
        original = os.replace

        def replace(src, dst):
            if dst == p.V2BX_CONFIG:
                raise OSError('write failed')
            original(src, dst)

        with patch.object(os, 'replace', replace):
            result = self.deploy()
        self.assertEqual(result['stage'], 'write')
        self.assertTrue(result['rolled_back'])
        for path in self.paths:
            self.assertEqual(path.read_bytes(), b'{"old":true}')
        p.svc_restart.assert_not_called()

    def test_failed_first_install_removes_new_files(self):
        for path in self.paths:
            path.unlink()
        p.svc_active.return_value = 'inactive'
        p.wait_stable.return_value = False
        p.run.side_effect = [(0, ''), (0, '')]
        self.assertTrue(self.deploy()['rolled_back'])
        self.assertEqual(p.run.call_count, 2)
        for path in self.paths:
            self.assertFalse(path.exists())

    def test_failed_restart_even_if_still_active(self):
        p.svc_restart.side_effect = [(1, ''), (0, '')]
        result = self.deploy()
        self.assertFalse(result['ok'])
        self.assertTrue(result['rolled_back'])
        p.wait_stable.assert_called_once_with(p.V2BX_SERVICE)
        for path in self.paths:
            self.assertEqual(path.read_bytes(), b'{"old":true}')

    def test_failed_compensation_not_reported_successful(self):
        p.wait_stable.return_value = False
        result = self.deploy()
        self.assertFalse(result['rolled_back'])
        self.assertEqual(len(result['rollback_errors']), 2)

    def test_manual_restore_crash_recovers_current_file(self):
        src = p.backup_file(p.SINGBOX_CONFIG, 'singbox')
        p.SINGBOX_CONFIG.write_text('{"current":1}')
        p.wait_stable.side_effect = [False, True]
        result = self.post('rollback', name=src.name)
        self.assertFalse(result['ok'])
        self.assertTrue(result['rolled_back'])
        self.assertEqual(p.SINGBOX_CONFIG.read_text(), '{"current":1}')

    def test_all_routes_hold_store_lock(self):
        def check_lock(service):
            self.assertTrue(self.store.lock.locked())
            return (1, '')
        p.svc_restart.side_effect = check_lock
        self.assertFalse(self.post('restart', service='v2bx')['ok'])
        p.wait_stable.assert_not_called()
        self.assertFalse(self.deploy('v2bx')['ok'])
        src = p.backup_file(p.SINGBOX_CONFIG, 'singbox')
        self.assertFalse(self.post('rollback', name=src.name)['ok'])
        self.assertEqual(p.svc_restart.call_count, 5)

    def test_backup_corrupted_before_recovery(self):
        def damage_backup(service):
            next(p.BACKUP_DIR.glob('*.v2bx.*.bak')).write_text('{}')
            return False
        p.wait_stable.side_effect = damage_backup
        result = self.deploy('v2bx')
        self.assertFalse(result['rolled_back'])
        self.assertIn('备份', result['rollback_errors'][0])
        p.svc_restart.assert_called_once()

    def test_unconfirmed_service_state(self):
        p.svc_active.return_value = 'unknown'
        p.wait_stable.side_effect = [False, True]
        self.assertFalse(self.deploy('v2bx')['rolled_back'])

    def test_bad_backup_never_committed(self):
        def bad_backup(path, tag):
            bad = self.root / 'broken.bak'
            bad.write_text('{}')
            return bad
        with patch.object(p, 'backup_file', bad_backup):
            self.assertEqual(self.deploy()['stage'], 'backup')
        for path in self.paths:
            self.assertEqual(path.read_bytes(), b'{"old":true}')
        p.svc_restart.assert_not_called()
