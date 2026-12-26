import base64
import http.server
import json
import os
from pathlib import Path
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import studio_agent as cli
from unittest.mock import patch

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aJ8sAAAAASUVORK5CYII=")
OPENSSL = shutil.which("openssl") or (r"C:\Program Files\Git\usr\bin\openssl.exe" if Path(r"C:\Program Files\Git\usr\bin\openssl.exe").is_file() else None)


class TestAgentCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.server = subprocess.Popen([sys.executable, "-u", "-X", "utf8", str(ROOT / "src/studio.py"),
              "--workspace", str(self.dir / "work"), "serve", "--port", "0"],
              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        def cleanup():
            self.server.terminate()
            self.server.wait(timeout=7)
            self.server.stdout.close()
        self.addCleanup(cleanup)
        self.origin = self.server.stdout.readline().strip().rstrip("/")
        self.assertRegex(self.origin, r"^http://127\.0\.0\.1:\d+$")

    def cmd(self, *a, ok=True, origin=None):
        env = dict(os.environ)
        env.pop("STUDIO_AGENT_PROXY", None)
        args = [str(ROOT / "studio-agent.cmd")] if os.name == "nt" else [sys.executable, str(ROOT / "src/studio_agent.py")]
        p = subprocess.run(args + ["--origin", origin or self.origin] + list(map(str, a)),
                           capture_output=True, timeout=15, env=env)
        self.assertNotIn(b"jason_session", p.stdout + p.stderr)
        self.assertNotIn(b'"token"', p.stdout + p.stderr)
        self.assertEqual(p.returncode, 0 if ok else 1, p.stdout + p.stderr)
        self.assertFalse(p.stderr if ok else p.stdout)
        result = json.loads(p.stdout if ok else p.stderr)
        self.assertEqual(result["api_version"], 1)
        return result.get("result", result)

    def test_public_contract_on_actual_studio(self):
        self.assertFalse(self.cmd("capabilities")["auto_render"])
        self.assertFalse(self.cmd("health")["live_generation"])
        self.assertIsNone(self.cmd("quota")["remaining_cu"])
        self.assertEqual(self.cmd("jobs")["jobs"], [])
        image = self.dir / "image.png"
        image.write_bytes(PNG)
        image_id = self.cmd("reference", image)["id"]
        self.assertFalse(list((self.dir / "work/assets").glob("*")))
        self.assertEqual(self.cmd("reference", image, "--apply")["id"], image_id)
        plan = self.dir / "shot.json"
        plan.write_text(json.dumps({"prompt": "A paper boat on still water.", "mode": "i2v", "backend": "pai",
                                   "duration": 5, "refs": [image_id]}), encoding="utf-8")
        self.assertTrue(self.cmd("draft", plan)["dry_run"])
        self.assertEqual(self.cmd("jobs")["jobs"], [])
        j = self.cmd("draft", plan, "--apply")["id"]
        self.assertEqual(self.cmd("jobs")["jobs"][0]["id"], j)
        job = self.cmd("job", j)
        self.assertEqual(job["state"], "blocked")
        self.assertNotIn("prompt", json.dumps(job))
        self.assertEqual(job["format"]["mode"], "i2v")
        api, native = self.dir / "api.json", self.dir / "native.json"
        for fmt, file in [("api", api), ("native", native)]:
            resp = self.cmd("workflow", j, "--format", fmt, "--out", file)
            self.assertFalse(resp["rendered"])
            self.assertEqual(resp["sha256"], cli.hashlib.sha256(file.read_bytes()).hexdigest())
            self.assertEqual(self.cmd("workflow", j, "--format", fmt, "--out", file, ok=False)["error"], "output_exists")
        nodes = json.loads(api.read_bytes())
        self.assertEqual(nodes["56"]["inputs"]["image"], image_id + ".png")
        self.assertEqual({int(n) for n in nodes}, {n["id"] for n in json.loads(native.read_bytes())["nodes"]})
        self.assertFalse(list((self.dir / "work").rglob("*.mp4")))

    def test_dry_run_without_endpoint_and_invalid_inputs(self):
        plan = self.dir / "spec.json"
        plan.write_text('{"prompt":"example"}', encoding="utf-8")
        self.assertTrue(self.cmd("draft", plan, origin="https://offline.invalid")["dry_run"])
        plan.write_text('{"prompt":"example","budget_fen":1}', encoding="utf-8")
        self.assertEqual(self.cmd("draft", plan, "--apply", ok=False)["error"], "budget")
        bad = self.dir / "image"
        bad.write_bytes(b"not a picture")
        self.assertEqual(self.cmd("reference", bad, "--apply", ok=False)["error"], "image_type")
        self.assertEqual(self.cmd("job", "not-an-id", ok=False)["error"], "job_id")
        self.assertEqual(self.cmd("health", origin="http://studio.example.invalid:444", ok=False)["error"], "endpoint")
        self.assertEqual(self.cmd("health", origin="https://studio.example.invalid", ok=False)["error"], "endpoint")

    def test_no_writes_when_paid_or_live_gate_unknown(self):
        from argparse import Namespace
        c = unittest.mock.Mock()
        for state in [{}, {"paid_enabled": False}, {"live_generation": True, "paid_enabled": False}]:
            with self.assertRaisesRegex(cli.Error, "explicitly forbid"):
                cli.perform(c, state, Namespace(command="draft"), {"prompt": "draft"}, None, None)
        c.request.assert_not_called()

    def test_origin_configuration(self):
        c = cli.Client("https://studio.example.invalid", "127.0.0.1:18948")
        self.assertTrue(c.tls)
        for origin, proxy in [("https://studio.example.invalid", "remote.example.invalid:99"),
                              ("https://name:password@studio.example.invalid", "127.0.0.1:18948"),
                              ("https://studio.example.invalid/?secret=1", "127.0.0.1:18948"),
                              ("http://localhost:8123", "localhost:19000")]:
            with self.assertRaises(cli.Error):
                cli.Client(origin, proxy)

    @unittest.skipUnless(OPENSSL, "isolated TLS fixture needs a local openssl command")
    def test_tls_device_session_via_bounded_connect_fixture(self):
        # This fixture serves fixed synthetic HTTPS responses on the same socket.
        # It never connects onward or forwards any traffic.
        cert = self.dir / "fixture.crt"
        key = self.dir / "fixture.key"
        subprocess.run([OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-keyout", str(key),
                        "-out", str(cert), "-subj", "/CN=studio.example.invalid", "-addext", "subjectAltName=DNS:studio.example.invalid"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        sid, token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        seen = []
        class TLSApp(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def reply(self, code, content, addcookie=False):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                if addcookie: self.send_header("Set-Cookie", "__Host-jason_session=" + sid + "; Secure; Path=/; HttpOnly")
                self.end_headers()
                self.wfile.write(json.dumps(content).encode())
            def do_GET(self):
                seen.append(self.path)
                if self.headers.get("Host") != "studio.example.invalid":
                    self.reply(403, {})
                elif self.path == "/api/access":
                    self.reply(200, {"authenticated": True, "private_https": True, "device_authenticated": True}, True)
                elif self.path == "/api/status" and self.headers.get("Cookie") == "__Host-jason_session=" + sid:
                    self.reply(200, {"title": "Jason AI Studio", "version": "fixture", "authenticated": True,
                                     "token": token, "live_generation": False, "paid_enabled": False})
                else: self.reply(401, {})
            def do_POST(self):
                seen.append(self.path)
                allowed = self.path == "/api/logout" and self.headers.get("Origin") == "https://studio.example.invalid" and self.headers.get("X-Studio-Token") == token
                self.reply(200 if allowed else 403, {"ok": allowed})
        class BoundConnect(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_CONNECT(self):
                if self.path != "studio.example.invalid:443":
                    self.send_error(403)
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.flush()
                with ctx.wrap_socket(self.connection, server_side=True) as inner:
                    TLSApp(inner, self.client_address, self.server)
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), BoundConnect)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            trusted = ssl.create_default_context(cafile=str(cert))
            c = cli.Client("https://studio.example.invalid", "localhost:" + str(srv.server_port))
            with patch.object(ssl, "create_default_context", return_value=trusted):
                self.assertEqual(c.session()["version"], "fixture")
                self.assertTrue(c.request("/api/logout", {})["ok"])
            self.assertEqual(seen, ["/api/access", "/api/status", "/api/logout"])
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=2)
