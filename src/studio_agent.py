"""Studio agent CLI v1: a bounded, JSON-speaking client for the existing private HTTP API."""
import argparse
import base64
import hashlib
import http.client
import json
import os
import re
import ssl
import sys
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlsplit

from server_mode import PrivatePolicy, ServerPolicyError

VERSION = 1
IMG_LIMIT = 4 * 1024 * 1024
DEFAULT_ORIGIN = "http://127.0.0.1:18641"
ID = re.compile(r"[a-f0-9]{16}")
DIGEST = re.compile(r"[a-f0-9]{64}")
PROXY_MATCH = re.compile(r"(?:127\.0\.0\.1|localhost):([1-9]\d{0,4})")
COMMANDS = {
    "health": "read service identity, version, authentication and generation gates",
    "jobs": "list up to 50 recent private work orders, metadata only",
    "job": "get a single work order and its safe execution metadata",
    "quota": "read the Studio cached quota snapshot, not a cloud API call",
    "draft": "validate a JSON planning spec; --apply saves to Studio",
    "reference": "validate a reference image; --apply uploads to Studio",
    "workflow": "export an existing Wan work order as api or native workflow JSON",
    "capabilities": "offline interface discovery",
}


class Error(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def require(test, code, message):
    if not test:
        raise Error(code, message)


def local_file(path, limit):
    require(path.is_file(), "input_file", "Input must be a regular file.")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    require(0 < len(data) <= limit, "input_size", "Input file size outside the supported range.")
    return data


def valid_draft(s):
    require(isinstance(s, dict) and not set(s) - {
        "prompt", "backend", "mode", "model", "ratio", "resolution", "fps", "duration", "refs", "budget_fen"
    }, "draft_fields", "Unsupported draft fields.")
    def word(k, maximum):
        v = s.get(k)
        return isinstance(v, str) and 0 < len(v.strip()) and len(v) <= maximum and "\x00" not in v
    require(word("prompt", 4000) and ("model" not in s or word("model", 120)), "draft_text", "Invalid prompt or model.")
    d = {"backend": "mock", "mode": "t2v", "ratio": "9:16", "resolution": 1080, "fps": 24,
         "duration": 5, "refs": [], "budget_fen": 0, "model": "auto", **s}
    require(d["backend"] in ("mock", "pai") and d["mode"] in ("i2v", "t2v", "character", "flf"),
            "draft_mode", "Only mock planning and locked PAI planning are available.")
    require(d["ratio"] in ("16:9", "9:16", "4:3", "3:4", "1:1") and type(d["fps"]) is int
            and d["fps"] in (24, 25, 30, 60) and type(d["resolution"]) is int and d["resolution"] in (720, 1080)
            and type(d["duration"]) is int and 1 <= d["duration"] <= 120, "draft_format", "Invalid video settings.")
    require(type(d["budget_fen"]) is int and d["budget_fen"] == 0, "budget", "Budget must be zero.")
    refs = d["refs"]
    require(isinstance(refs, list) and {"t2v": 0, "i2v": 1, "character": 1, "flf": 2}[d["mode"]] <= len(refs) <= 3
            and all(isinstance(k, str) and DIGEST.fullmatch(k) for k in refs), "refs", "Expected imported image IDs.")
    return d


class Client:
    """One command uses an in-memory same-origin session. Never reads browser cookies."""
    def __init__(self, origin, proxy):
        self.cookie = None
        self.token = None
        try:
            url = urlsplit(origin)
            self.tls = url.scheme == "https"
            if self.tls:
                self.origin = PrivatePolicy.parse(origin).origin
                require(proxy is not None, "endpoint", "Private HTTPS requires the dedicated loopback proxy.")
            else:
                require(re.fullmatch(r"http://(?:localhost|127\.0\.0\.1):[1-9]\d{0,4}/?", origin)
                        and 0 < url.port < 65536 and proxy is None, "endpoint", "HTTP is allowed only on explicit loopback.")
                self.origin = origin.rstrip("/")
            self.host, self.port = url.hostname, url.port or 443
            if proxy is not None:
                m = PROXY_MATCH.fullmatch(proxy)
                require(m and int(m[1]) < 65536, "proxy", "Expected a loopback proxy as host:port.")
                self.proxy_port = int(m[1])
        except (ServerPolicyError, ValueError):
            raise Error("endpoint", "Invalid Studio origin.") from None

    def request(self, path, payload=None, binary=False):
        headers = {"Accept": "application/json", "Host": urlsplit(self.origin).netloc}
        if self.cookie:
            headers["Cookie"] = self.cookie
        if payload is not None:
            require(self.token is not None, "auth", "Missing authenticated write session.")
            headers.update({"Content-Type": "application/json", "X-Studio-Token": self.token, "Origin": self.origin})
        c = (http.client.HTTPSConnection("127.0.0.1", self.proxy_port, context=ssl.create_default_context(), timeout=10)
             if self.tls else http.client.HTTPConnection(self.host, self.port, timeout=10))
        if self.tls:
            c.set_tunnel(self.host, self.port)  # TLS checks the destination host, not the proxy.
        try:
            body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
            c.request("GET" if payload is None else "POST", path, body, headers)
            r = c.getresponse()
            if not 200 <= r.status < 300:
                if 300 <= r.status < 400:
                    raise Error("redirect_denied", "Studio redirected the request; no redirect was followed.")
                raise Error("http_" + str(r.status), "Studio refused the request; verify access, resource and server version.")
            mime = r.getheader("Content-Type", "").split(";")[0].lower()
            require(mime == ("application/octet-stream" if binary else "application/json"),
                    "response_type", "Unexpected Studio response format.")
            name = "__Host-jason_session" if self.tls else "jason_session"
            cookie = SimpleCookie()
            cookie.load(r.getheader("Set-Cookie", ""))
            if name in cookie:
                v = cookie[name].value
                require(re.fullmatch(r"[A-Za-z0-9_-]{20,150}", v), "auth", "Invalid session response.")
                self.cookie = name + "=" + v
            data = r.read(1024 * 1024 + 1)
            require(len(data) <= 1024 * 1024, "response_size", "Studio response too large.")
            return data if binary else json.loads(data)
        except (OSError, http.client.HTTPException) as e:
            # POST may have reached server even when no response arrived; do not retry.
            if payload is not None:
                raise Error("write_unconfirmed", "Write result unknown. Inspect Studio before repeating.") from e
            raise Error("connection", "Studio unavailable. Check the private connection and TLS.") from e
        finally:
            c.close()

    def session(self):
        a = self.request("/api/access")
        require(a.get("authenticated") is True and self.cookie, "auth", "An existing authorized device connection is required.")
        if self.tls:
            require(a.get("private_https") is True and a.get("device_authenticated") is True,
                    "auth", "The private server did not confirm the device.")
        s = self.request("/api/status")
        require(s.get("title") == "Jason AI Studio" and s.get("authenticated") is True, "service", "Not an authenticated Studio response.")
        tok = s.get("token")
        require(isinstance(tok, str) and re.fullmatch(r"[A-Za-z0-9_-]{20,150}", tok), "auth", "Invalid session response.")
        self.token = tok
        return s


def metadata(job):
    result = {k: job[k] for k in ("id", "created", "state", "stage", "attempts") if k in job}
    if isinstance(job.get("spec"), dict):
        result["format"] = {k: job["spec"].get(k) for k in ("backend", "mode", "ratio", "resolution", "fps", "duration")}
    return result


def run(args):
    cmd = args.command
    if cmd == "capabilities":
        return {"commands": COMMANDS, "auto_render": False, "codex_process": False, "mcp_server": False}
    if cmd in ("job", "workflow"):
        require(ID.fullmatch(args.id), "job_id", "Expected a full 16-character job ID.")
    if cmd == "draft":
        try:
            spec = valid_draft(json.loads(local_file(args.file, 64 * 1024).decode("utf-8-sig")))
        except (UnicodeError, json.JSONDecodeError):
            raise Error("draft_json", "Expected UTF-8 JSON.") from None
        if not args.apply:
            return {"dry_run": True, "written": False, "backend": spec["backend"], "budget_fen": 0}
    if cmd == "reference":
        data = local_file(args.file, IMG_LIMIT)
        require(data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))
                or data[:4] == b"RIFF" and data[8:12] == b"WEBP", "image_type", "Expected PNG, JPEG, or WebP.")
        digest = hashlib.sha256(data).hexdigest()
        if not args.apply:
            return {"dry_run": True, "written": False, "id": digest, "bytes": len(data)}
    c = Client(args.origin, args.proxy)
    st = c.session()
    try:
        return perform(c, st, args, spec if cmd == "draft" else None,
                       data if cmd == "reference" else None, digest if cmd == "reference" else None)
    finally:
        # Release just this CLI session so repeated calls do not evict a user's browser session.
        if c.token and c.cookie:
            try:
                c.request("/api/logout", {})
            except (Error, ValueError, OSError):
                pass


def perform(c, st, args, spec, data, digest):
    cmd = args.command
    if cmd == "health":
        return {k: st.get(k) for k in ("title", "version", "authenticated", "private_https", "device_authenticated", "live_generation", "paid_enabled")}
    if cmd == "jobs":
        return {"jobs": [metadata(j) for j in st["jobs"]]}
    if cmd == "job":
        return metadata(c.request("/api/jobs/" + args.id))
    if cmd == "quota":
        d = c.request("/api/gpu-quota")
        s = d.get("snapshot") or {}
        return {"connection": d.get("connection"), "remaining_cu": d.get("remaining_cu"),
                "checked_at": s.get("checked_at"), "estimated_minutes": d.get("estimated_minutes"),
                "source": d.get("source"), "is_current_month": d.get("is_current_month")}
    if cmd == "workflow":
        graph = c.request(f"/api/workflow/{args.id}/{args.format}", binary=True)
        decoded = json.loads(graph)
        require(isinstance(decoded, dict) and (decoded.get("version") == 0.4 and isinstance(decoded.get("nodes"), list)
            if args.format == "native" else decoded and all(isinstance(n, dict) and "class_type" in n for n in decoded.values())),
            "workflow", "Unexpected exported workflow.")
        try:
            with os.fdopen(os.open(args.out, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as f:
                f.write(graph)
        except FileExistsError:
            raise Error("output_exists", "Output already exists. Choose a new private file.") from None
        return {"written": True, "format": args.format, "bytes": len(graph), "sha256": hashlib.sha256(graph).hexdigest(), "rendered": False}
    require(st.get("live_generation") is False and st.get("paid_enabled") is False, "gate", "Writes disabled: server must explicitly forbid live and paid generation.")
    if cmd == "draft":
        key = c.request("/api/jobs", spec).get("id")
        require(isinstance(key, str) and ID.fullmatch(key), "write_unconfirmed", "Draft response unconfirmed; inspect jobs before retrying.")
        return {"id": key, "written": True, "rendered": False, "budget_fen": 0}
    if cmd == "reference":
        key = c.request("/api/assets", {"data": base64.b64encode(data).decode("ascii")}).get("id")
        require(key == digest, "write_unconfirmed", "Reference response unconfirmed; inspect assets before retrying.")
        return {"id": key, "bytes": len(data), "written": True}
    raise Error("command", "Unknown command.")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--origin", default=os.getenv("STUDIO_AGENT_ORIGIN", DEFAULT_ORIGIN), help="Studio origin, no path or credentials")
    p.add_argument("--proxy", default=os.getenv("STUDIO_AGENT_PROXY") or None, help="Existing dedicated loopback HTTP CONNECT proxy host:port (HTTPS only)")
    sp = p.add_subparsers(dest="command", required=True)
    for name in COMMANDS:
        a = sp.add_parser(name, help=COMMANDS[name])
        if name in ("draft", "reference"):
            a.add_argument("file", type=Path)
            a.add_argument("--apply", action="store_true")
        if name in ("job", "workflow"):
            a.add_argument("id")
        if name == "workflow":
            a.add_argument("--format", choices=("api", "native"), required=True)
            a.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    try:
        result = run(args)
        print(json.dumps({"ok": True, "api_version": VERSION, "result": result}, ensure_ascii=True, separators=(",", ":")))
        return 0
    except (Error, ValueError, KeyError, TypeError, OSError, AttributeError) as e:
        error = e if isinstance(e, Error) else Error("invalid_input_or_response", "Invalid input, output path or Studio response.")
        print(json.dumps({"ok": False, "api_version": VERSION, "error": error.code, "message": str(error)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
