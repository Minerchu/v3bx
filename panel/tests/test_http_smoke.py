"""In-process browser API smoke tests, bound to loopback, no system commands."""
import http.client
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "panel.py"


class PanelWireSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="v3bx-panel-smoke-")
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        scope = patch.dict(os.environ, {
            "PANEL_DIR": str(root / "panel"),
            "CERT_DIR": str(root / "certs"),
            "V2BX_CONFIG": str(root / "v2bx" / "config.json"),
            "SINGBOX_CONFIG": str(root / "singbox" / "config.json"),
            "V2BX_BIN": str(root / "nonexistent-v2bx"),
            "SINGBOX_BIN": str(root / "nonexistent-singbox"),
            "ACME_BIN": str(root / "nonexistent-acme"),
            "PANEL_BIND": "127.0.0.1",
            "PANEL_PORT": "0",
        })
        scope.start()
        cls.addClassCleanup(scope.stop)
        spec = importlib.util.spec_from_file_location("v3bx_panel_wire_fixture", SCRIPT)
        app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        cls.app = app
        app.ensure_dirs()
        app.V2BX_CONFIG.parent.mkdir()
        app.V2BX_CONFIG.write_text(json.dumps({"Nodes": [{
            "ApiHost": "https://fixture.example.test", "ApiKey": "synthetic-test-only",
            "NodeID": 42, "NodeType": "vless", "Core": "sing",
        }]}), encoding="utf-8")
        app.AUTH_FILE.write_text(json.dumps({
            **app.hash_password("temporary fixture password"), "user": "fixture-admin",
        }), encoding="utf-8")

        def fake_command(argv, *args, **kwargs):
            if argv[0] == "systemctl":
                if "is-active" in argv:
                    return 0, "active"
                if "is-enabled" in argv:
                    return 0, "enabled"
                if "show" in argv:
                    return 0, "Id=V2bX.service\nActiveState=active\nUnitFileState=enabled\nNRestarts=0\n"
            return 1, ""

        app.run = fake_command
        app.ipv6_probe = lambda: {"ok": False, "addrs": [], "route": False, "target": "",
                                  "detail": "fixture only", "ts": 0}
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.addClassCleanup(server.server_close)
        cls.server = server
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 3)
        cls.addClassCleanup(server.shutdown)

    def request(self, endpoint, payload=None, token=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(conn.close)
        headers = {}
        body = None
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload)
        conn.request("GET" if payload is None else "POST", endpoint, body, headers)
        response = conn.getresponse()
        content = response.read().decode()
        return response.status, content

    def login(self):
        status, raw = self.request("/api/login", {
            "user": "fixture-admin", "password": "temporary fixture password",
        })
        self.assertEqual(status, 200)
        return json.loads(raw)["token"]

    def test_serves_panel_and_login_gate(self):
        status, html = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn("<!doctype html>", html.lower())
        self.assertIn("部署", html)
        self.assertEqual(self.request("/api/state")[0], 401)

    def test_legacy_state_and_connect_contract(self):
        token = self.login()
        status, raw = self.request("/api/state", token=token)
        self.assertEqual(status, 200)
        self.assertNotIn("synthetic-test-only", raw)
        state = json.loads(raw)
        self.assertEqual(state["nodes"][0]["nodeId"], 42)
        self.assertIn("v2bx", state["services"])
        status, raw = self.request("/api/connect", token=token)
        self.assertEqual(status, 200)
        self.assertNotIn("synthetic-test-only", raw)
        connect = json.loads(raw)
        self.assertTrue(connect["hasKey"])
        self.assertEqual(connect["nodes"][0]["nodeId"], 42)

    def test_bootstrap_preserves_legacy_wire_contract(self):
        self.assertEqual(self.request("/api/bootstrap")[0], 401)
        token = self.login()
        status, raw = self.request("/api/bootstrap", token=token)
        self.assertEqual(status, 200)
        self.assertNotIn("synthetic-test-only", raw)
        snapshot = json.loads(raw)
        self.assertEqual(snapshot["state"]["nodes"][0]["nodeId"], 42)
        self.assertEqual(snapshot["connect"]["nodes"][0]["nodeId"], 42)
        self.assertIn("protocols", snapshot["meta"])
        self.assertIsNone(snapshot["state"]["ipv6"])
        status, raw = self.request("/api/ipv6", token=token)
        self.assertEqual(status, 200)
        self.assertIs(json.loads(raw)["enabled"], False)

    def test_backup_list_is_empty_on_fresh_panel(self):
        status, raw = self.request("/api/backups", token=self.login())
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["backups"], [])


if __name__ == "__main__":
    unittest.main()
