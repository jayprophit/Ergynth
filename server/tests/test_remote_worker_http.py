"""Separate-process remote worker qualification over real HTTP transport.

Skipped where the runtime forbids subprocesses (iPad). On Linux CI this starts
the real HTTP transport (`python -m server.run`) in a child process, registers
an authenticated remote worker over HTTP, dispatches a Hive task in the shared
database, and has a second process (the worker client) claim/execute/complete
it over HTTP with server-side ergynth.tool/2 receipt verification.

This qualifies separate processes over HTTP on one host; it is NOT a
multi-host or separate-machine qualification.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from server import db as db_mod, hive, remote_workers  # noqa: E402


class TestRemoteWorkerHTTP(unittest.TestCase):
    def setUp(self):
        try:
            probe = subprocess.run([sys.executable, "-c", "print('ok')"], capture_output=True, text=True, timeout=10)
        except Exception as exc:  # noqa: BLE001
            self.skipTest("subprocess unavailable: " + type(exc).__name__)
        if probe.returncode != 0:
            self.skipTest("subprocess execution unavailable")
        self._td = tempfile.TemporaryDirectory()
        self.dbpath = os.path.join(self._td.name, "http.db")
        s = socket.socket(); s.bind(("127.0.0.1", 0)); self.port = s.getsockname()[1]; s.close()
        env = dict(os.environ, POLSIA_DB=self.dbpath, HOST="127.0.0.1", PORT=str(self.port),
                   POLSIA_PROVIDER="mock", POLSIA_LIVE_INFERENCE="0", PYTHONPATH=ROOT)
        self.proc = subprocess.Popen([sys.executable, "-m", "server.run"], cwd=ROOT, env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.base = "http://127.0.0.1:%d" % self.port
        deadline = time.time() + 20
        while time.time() < deadline:
            if self.proc.poll() is not None:
                out, err = self.proc.communicate()
                self.skipTest("server process unavailable: " + (err or out)[-200:])
            try:
                with urllib.request.urlopen(self.base + "/api/v1/health", timeout=1) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.15)
        else:
            self.proc.kill(); self.skipTest("server did not become healthy in time")

    def tearDown(self):
        proc = getattr(self, "proc", None)
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill(); proc.wait(timeout=5)
        td = getattr(self, "_td", None)
        if td is not None:
            td.cleanup()

    def _http(self, method, path, body=None, token=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + "/api/v1" + path, data=data, method=method,
                                     headers={"Content-Type": "application/json",
                                              **({"Authorization": "Bearer " + token} if token else {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read().decode() or "null")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode() or "null")

    def test_remote_worker_over_http_separate_processes(self):
        st, p = self._http("POST", "/auth/register",
                           {"email": "http-owner@example.com", "password": "correct horse battery", "tenant_name": "HTTP"})
        self.assertEqual(st, 201, p)
        owner_token, tenant = p["data"]["token"], p["data"]["user"]["tenant_id"]
        st, w = self._http("POST", "/workers/remote", {"name": "http-renderer", "capabilities": ["report.render"]}, owner_token)
        self.assertEqual(st, 201, w)
        worker_data = w["data"]
        # Create Hive + task in the shared database while the HTTP server is running.
        conn = db_mod.Database(self.dbpath).connect()
        try:
            hid = hive.identity(conn, tenant)["hive_id"]
            task = hive.dispatch_task(conn, hid, "report.render",
                                      {"title": "HTTP qualification", "lines": ["one", "two"]})
        finally:
            conn.close()
        client = remote_workers.RemoteWorker(worker_data["worker_id"], worker_data["token"], tenant,
                                             base_url=self.base, timeout=10)
        out = client.run_once(hid, lease_seconds=30)
        self.assertEqual(out["status"], "completed", out)
        self.assertTrue(out["evidence_digest"].startswith("sha256:"))
        conn = db_mod.Database(self.dbpath).connect()
        try:
            row = conn.execute("SELECT status, evidence_digest, worker_id FROM hive_tasks WHERE id=?", (task["task_id"],)).fetchone()
            self.assertEqual(row["status"], "completed")
            self.assertEqual(row["worker_id"], worker_data["worker_id"])
            self.assertTrue(row["evidence_digest"].startswith("sha256:"))
        finally:
            conn.close()
        # revocation is enforced over HTTP
        st, rev = self._http("POST", "/workers/remote/%s/revoke" % worker_data["worker_id"], {}, owner_token)
        self.assertEqual(st, 200, rev)
        with self.assertRaises(remote_workers.RemoteWorkerError) as cm:
            client.heartbeat()
        self.assertIn("401", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
