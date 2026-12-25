"""Check the native account page and scoped credential routing on loopback only."""

import argparse
import hashlib
import json
import os
import secrets
import subprocess
import tempfile
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

MANIFEST = "/api/v2/content/manifest"
PAYLOAD = "/api/v2/content/versions/7"
FEEDBACK = "/api/v2/feedback"
STATUS = "/api/v2/payroll-mail/status"


def run_case(exe: Path, mode: str) -> None:
    payroll, content, feedback = (secrets.token_urlsafe(n) for n in (48, 72, 96))
    expires = int(time.time()) + 300
    cloud = {
        "access_token": payroll,
        "expires_at": expires,
        "account_id": "128",
        "device_id": str(uuid.uuid4()),
        "info": {
            "username": "123****4567",
            "status": "active",
            "account_id": "128",
            "can_start_work": True,
            "scope": ["account:read", "payroll-mail"],
            "entitlement": {"expires_at": "2035-01-01T00:00:00Z"},
        },
        "workspace": {
            "content_token": content,
            "feedback_token": feedback,
            "expires_at": expires - 30,
        },
    }
    routes = {
        ("GET", MANIFEST): content,
        ("GET", PAYLOAD): content,
        ("GET", STATUS): payroll,
        ("POST", FEEDBACK): feedback,
    }
    calls = []
    submissions = []
    errors = []
    payload = b'{"contactText":"QA contact A"}'
    response = {"code": "feedback_submitted", "feedback_id": str(uuid.uuid4())}
    replies = [
        (503, {"code": "unavailable"}),
        (200, response),
        (201, {**response, "code": "unexpected"}),
        (201, {**response, "feedback_id": "not-a-uuid"}),
        (201, response),
    ]

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # No request paths, headers or bodies in diagnostics.

        def reply(self, status, data, redirect=None):
            raw = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(status)
            if redirect:
                self.send_header("Location", redirect)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def handle_call(self):
            token = routes.get((self.command, self.path))
            if (
                self.server is not origin
                or not token
                or self.headers.get_all("Authorization") != ["Bearer " + token]
            ):
                errors.append("unexpected origin, method, path or credential")
                self.reply(403, {})
                return
            calls.append(self.path)
            if self.path == MANIFEST:
                time.sleep(0.2)
                entry = {
                    "key": "support-config",
                    "kind": "support",
                    "state": "published",
                    "version": 7,
                    "bytes": len(payload),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                    "url": foreign_url if mode == "foreign" else PAYLOAD,
                }
                self.reply(200, {"schemaVersion": 1, "entries": [entry]})
            elif self.path == PAYLOAD:
                if mode == "redirect":
                    self.reply(302, {}, foreign_url)
                else:
                    self.reply(200, payload.replace(b'A"', b'B"') if mode == "tamper" else payload)
            elif self.path == STATUS:
                self.reply(
                    200,
                    {
                        "apiVersion": 1,
                        "senderState": "unconfigured",
                        "available": False,
                        "canSend": False,
                        "senderAddress": "",
                        "senderRevision": "1",
                        "limits": {
                            "maxItems": 100,
                            "maxAttachmentBytes": 1048576,
                            "maxBatchBytes": 10485760,
                            "controlJsonBytes": 16384,
                            "maxItemMetadataBytes": 16384,
                        },
                    },
                )
            else:
                try:
                    size = int(self.headers["Content-Length"])
                    if not 0 < size <= 8192:
                        raise ValueError
                    body = json.loads(self.rfile.read(size))
                    submission = uuid.UUID(body["submission_id"])
                    if (
                        submission.int == 0
                        or body["content"] != "测" * 199 + "💡"
                        or set(body) != {"content", "submission_id"}
                        or len(submissions) >= len(replies)
                    ):
                        raise ValueError
                except (KeyError, ValueError, TypeError, AttributeError):
                    errors.append("invalid submission")
                    self.reply(400, {})
                    return
                submissions.append(submission)
                self.reply(*replies[len(submissions) - 1])

        do_GET = handle_call
        do_POST = handle_call

    with (
        ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as origin,
        ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as foreign,
        tempfile.TemporaryDirectory() as tmp,
    ):
        foreign_url = f"http://127.0.0.1:{foreign.server_port}{PAYLOAD}"
        cloud["origin"] = f"http://127.0.0.1:{origin.server_port}"
        config = {"cloud": cloud, "reject_content": mode != "valid"}
        env = os.environ.copy()
        sdk = Path.home() / "Qt"
        qt = sdk / "5.9/mingw53_32"
        env.update(dict.fromkeys(("TEMP", "TMP", "APPDATA", "LOCALAPPDATA"), tmp))
        env["PATH"] = os.pathsep.join(
            [str(qt / "bin"), str(sdk / "Tools/mingw530_32/bin"), env["PATH"]]
        )
        env["QT_PLUGIN_PATH"] = str(qt / "plugins")
        env["QT_QPA_PLATFORM"] = "offscreen"
        for server in (origin, foreign):
            Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        try:
            proc = subprocess.run(
                [str(exe.resolve())],
                cwd=tmp,
                env=env,
                timeout=70,
                input=(json.dumps(config) + "\n").encode(),
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        finally:
            origin.shutdown()
            foreign.shutdown()
        for raw in [proc.stdout, proc.stderr] + [
            path.read_bytes() for path in Path(tmp).rglob("*") if path.is_file()
        ]:
            if any(token.encode() in raw for token in (payroll, content, feedback)):
                raise RuntimeError("Credential appeared in output or a temporary file")
        if errors:
            raise RuntimeError(f"{mode} rejected by fixture: {errors[0]}")
        if proc.returncode:
            raise RuntimeError(f"{mode} native QA failed at step {proc.returncode:#x}")
        expected = [MANIFEST] if mode == "foreign" else [MANIFEST, PAYLOAD]
        if mode == "valid":
            expected += [STATUS] + [FEEDBACK] * len(replies)
            if len(set(submissions)) != 1:
                raise RuntimeError("Feedback retry changed submission ID")
        if calls != expected:
            raise RuntimeError(f"{mode} unexpected request sequence")
        print(f"CHECK workspace {mode}=ok requests={len(calls)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--exe",
        type=Path,
        default=Path(__file__).resolve().parents[2] / ".dev-state/tax-embedded-workspace-check.exe",
    )
    args = parser.parse_args()
    for mode in ("valid", "tamper", "foreign", "redirect"):
        run_case(args.exe, mode)


if __name__ == "__main__":
    main()
