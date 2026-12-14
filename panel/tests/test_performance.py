"""Offline tests: python3 -m unittest discover -s panel/tests -p 'test_performance.py'."""
import concurrent.futures
import importlib.util
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch


def load_panel():
    path = Path(__file__).resolve().parents[1] / 'panel.py'
    spec = importlib.util.spec_from_file_location('perf_panel', path)
    result = importlib.util.module_from_spec(spec)
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            'PANEL_DIR': tmp, 'V2BX_CONFIG': tmp + '/a.json',
            'SINGBOX_CONFIG': tmp + '/b.json', 'V2BX_BIN': tmp + '/a',
            'SINGBOX_BIN': tmp + '/b'}, clear=True):
        spec.loader.exec_module(result)
    return result


panel = load_panel()


def handler():
    obj = object.__new__(panel.Handler)
    obj._authed = lambda: True
    obj._json = lambda value: value
    return obj


def rows(count):
    return [dict(owner='v2bx', nodeId=i+1, uid=str(i), core='sing', nodeType='vmess')
            for i in range(count)]


def validate(nodes):
    obj = handler()
    obj._body = lambda: {'nodes': nodes}
    return obj._api_post('/api/validate')['errors']


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        panel._ipv6_cache.update(ts=0.0, res=None)

    def test_bootstrap(self):
        def command(args, **kwargs):
            self.assertEqual(args[:2], ['systemctl', 'show'])
            return 0, 'ActiveState=active\nUnitFileState=enabled\nNRestarts=3'
        with patch.object(panel, 'run', side_effect=command) as run, \
                patch.object(panel.store, 'current_ports', return_value=[]), \
                patch.object(panel, 'ipv6_probe', return_value={'ok': False}) as probe, \
                patch.object(panel.store, 'read_json', wraps=panel.store.read_json) as reads:
            obj = handler()
            first = obj._api_get('/api/bootstrap')
            self.assertEqual(run.call_count, 2)
            self.assertEqual(reads.call_count, 2)
            probe.assert_not_called()
            self.assertIsNone(first['state']['ipv6'])
            self.assertEqual(first['meta']['services'], first['state']['services'])
            svc = first['connect']['service']
            self.assertEqual((svc['active'], svc['enabled'], svc['restarts']),
                             ('active', 'enabled', '3'))
            self.assertEqual(obj._api_get('/api/connect'), first['connect'])
            self.assertEqual(obj._api_get('/api/meta'), first['meta'])
            state = obj._api_get('/api/state')
            self.assertFalse(state['ipv6']['detected']['ok'])
            self.assertEqual(set(state), set(first['state']))
            self.assertIsNotNone(obj._api_get('/api/bootstrap')['state']['ipv6'])
            probe.assert_called_once()

    def test_nonblocking_single_flight(self):
        started, release = threading.Event(), threading.Event()
        def probe():
            started.set()
            release.wait(3)
            return {'ok': True}
        with patch.object(panel, 'ipv6_probe', side_effect=probe) as run, \
                concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            jobs = [pool.submit(panel.ipv6_state) for _ in range(4)]
            try:
                self.assertTrue(started.wait(2))
                self.assertIsNone(panel.ipv6_state(cached_only=True))
            finally:
                release.set()
            self.assertTrue(all(job.result()['enabled'] for job in jobs))
            run.assert_called_once()
            panel.ipv6_state(force=True)
            self.assertEqual(run.call_count, 2)

    def test_auth_required(self):
        obj = handler()
        obj._authed = lambda: False
        obj._err = lambda message, code: code
        self.assertEqual(obj._api_get('/api/bootstrap'), 401)


class ValidationTests(unittest.TestCase):
    def test_linear_iteration(self):
        class Counted(list):
            passes = 0
            def __iter__(self):
                self.passes += 1
                return super().__iter__()
        nodes = Counted(rows(1000))
        self.assertFalse(any(e.get('uid') for e in validate(nodes)))
        self.assertLessEqual(nodes.passes, 6)

    def test_duplicate_and_invalid(self):
        nodes = rows(5)
        nodes[0]['nodeId'] = 'bad'
        nodes[1]['nodeId'] = '3'
        ids = [e['uid'] for e in validate(nodes) if e['field'] == 'nodeId']
        self.assertEqual(ids, ['0', '1', '2'])
        for n, port in zip(nodes, (7, 8, 9, 7, 'bad')):
            n.update(owner='singbox', listenPort=port)
        nodes[1]['stlsDetourPort'] = 9
        ids = [e['uid'] for e in validate(nodes) if e['field'] == 'listenPort' and 'uid' in e]
        self.assertEqual(ids, ['0', '2', '3', '4'])

    def test_request_local_cache(self):
        nodes = rows(8)
        for i, n in enumerate(nodes):
            n['cert'] = dict(mode='self' if i % 2 else 'dns',
                             provider='cloudflare', domain='example.invalid')
        with patch.object(panel, 'cert_info', return_value={'state': 'missing'}) as cert, \
                patch.object(panel, 'load_creds', return_value={}) as creds:
            validate(nodes)
            cert.assert_called_once()
            creds.assert_called_once()
            validate(nodes)
            self.assertEqual((cert.call_count, creds.call_count), (2, 2))
