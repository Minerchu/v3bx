"""Offline regression tests. No network, service, or external ACME account."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode


def load_panel(tmp):
    spec = importlib.util.spec_from_file_location('certificate_panel', Path(__file__).resolve().parents[1] / 'panel.py')
    panel = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, PANEL_DIR=str(tmp)):
        spec.loader.exec_module(panel)
    panel.CERT_DIR = tmp
    return panel


class Certificates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.p = load_panel(self.root)
        self.domain = 'demo.example.test'
        self.cert, self.key = self.p.cert_paths(self.domain)

    def get(self, route, **params):
        handler = self.p.Handler.__new__(self.p.Handler)
        handler.path = route + '?' + urlencode(params)
        handler._authed = lambda: True
        handler._json = lambda value: value
        return handler._api_get(route)

    def issue(self, mode='self'):
        return self.p.issue_cert(self.domain, mode, '', {}, '', '')

    def pair(self):
        return self.cert.read_bytes(), self.key.read_bytes()

    def test_status(self):
        result = self.issue()
        self.assertEqual(result['activation'], 'pending_deploy')
        info = self.get('/api/cert/status', domain=self.domain)
        self.assertTrue(info['keyChecked'])
        self.assertEqual(info['activation'], 'unverified')
        self.assertEqual(self.key.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.get('/api/cert/status', domain=self.domain, path=str(self.root/'missing'))['state'], 'missing')
        with patch.object(time, 'time', return_value=time.time()+4000*86400):
            self.assertEqual(self.p.cert_info(self.cert)['state'], 'expired')
        with patch.object(time, 'time', return_value=time.time()-3600):
            self.assertEqual(self.p.cert_info(self.cert)['state'], 'not_yet_valid')
        self.key.unlink()
        self.assertEqual(self.get('/api/cert/status', domain=self.domain)['state'], 'key_missing')

    def test_wildcard_and_wrong_key(self):
        self.issue()
        wc, wk = self.root/'wc', self.root/'wk'
        self.assertTrue(self.p.self_sign('*.example.test', wc, wk)['ok'])
        self.assertEqual(self.p.cert_info(wc, self.domain, wk)['state'], 'ok')
        for host in ['example.test', 'two.' + self.domain, 'wrong.invalid']:
            self.assertEqual(self.p.cert_info(wc, host, wk)['state'], 'mismatch')
        self.assertEqual(self.p.cert_info(wc, self.domain, self.key)['state'], 'key_invalid')
        before = self.pair()
        with self.assertRaises(ValueError):
            self.p._publish_pair(self.domain, wc, self.key, self.cert, self.key, False)
        self.assertEqual(before, self.pair())

    def test_rollback(self):
        self.issue()
        before = self.pair()
        original = os.replace
        def fail_second(src, dst):
            if dst == self.cert:
                raise OSError('synthetic failure')
            return original(src, dst)
        with patch.object(os, 'replace', fail_second):
            self.assertFalse(self.issue()['ok'])
        self.assertEqual(before, self.pair())

    def test_stale_files_never_mask_failed_issue_or_install(self):
        self.issue()
        before = self.pair()
        self.p.ACME = sys.executable
        for rc in [1, 0]:
            with patch.object(self.p, '_run_acme', return_value=(rc, 'cert success; skipping')):
                self.assertFalse(self.issue('http')['ok'])
            self.assertEqual(before, self.pair())

    def test_ca_fixture(self):
        ca, cak, csr, leaf, key = [self.root / name for name in ('ca.crt','ca.key','req','leaf','private')]
        def openssl(*args):
            subprocess.run(['openssl', *args], check=True, capture_output=True)
        openssl('req', '-new', '-x509', '-nodes', '-newkey', 'rsa:2048', '-subj', '/CN=Fixture CA', '-keyout', cak, '-out', ca)
        openssl('req', '-new', '-nodes', '-newkey', 'rsa:2048', '-subj', '/CN='+self.domain, '-keyout', key, '-out', csr)
        openssl('x509','-req','-days','60','-in',csr,'-CA',ca,'-CAkey',cak,'-CAcreateserial','-out',leaf)
        self.p.ACME = sys.executable
        def fixture(args, **kw):
            dest = Path(args[args.index('--cert-home')+1]) / (self.domain+'_ecc')
            dest.mkdir()
            shutil.copyfile(leaf, dest/'fullchain.cer')
            shutil.copyfile(key, dest/(self.domain+'.key'))
            return 0, ''
        with patch.dict(os.environ, SSL_CERT_FILE=str(ca)), patch.object(self.p, '_run_acme', side_effect=fixture) as runner:
            result = self.issue('http')
            self.assertTrue(result['ok'], result)
            self.assertTrue(self.issue('http')['existed'])
            self.assertEqual(runner.call_count, 1)

    def test_silent_child(self):
        start = time.monotonic()
        rc, _ = self.p._run_acme([sys.executable, '-c', 'import time;time.sleep(15)'], .15, None, lambda _: None)
        self.assertEqual(rc, 124)
        self.assertLess(time.monotonic()-start, 3)

    def test_running_job_and_absolute_cursor(self):
        p = self.p
        ready, finish = threading.Event(), threading.Event()
        def fake(*args, logger=None):
            for i in range(1300):
                logger(str(i))
            ready.set()
            finish.wait(5)
            return {'ok': True}
        args = [self.domain, 'http', '', {}, '', '']
        with patch.object(p, 'issue_cert', fake):
            jid = p.cert_job_start(*args)['job']
            try:
                self.assertTrue(ready.wait(3))
                p.CERT_JOBS[jid]['t0'] -= 2000
                self.assertEqual(jid, p.cert_job_start(*args)['job'])
                self.assertFalse(p.cert_job_start('another.example.test', *args[1:])['ok'])
                first = self.get('/api/cert/job', id=jid, since=0)
                self.assertEqual((400,1300), (first['dropped'],first['next']))
                self.assertEqual(self.get('/api/cert/job', id=jid, since=1299)['lines'], ['1299'])
                self.assertEqual(self.get('/api/cert/job', id=jid, since=1300)['lines'], [])
            finally:
                finish.set()
