"""Run the separate -Check target with a local, read-only payroll status endpoint."""

import argparse
import json
import os
import re
import secrets
import subprocess
import tempfile
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread


def run(qa_exe, cloud, folder):
    payload = {"cloud": cloud, "archive_dir": str(folder.resolve()), "customer_id": "qa-customer"}
    environment = os.environ.copy()
    sdk = Path.home() / "Qt"
    qt = sdk / "5.9/mingw53_32"
    environment["PATH"] = os.pathsep.join(
        [str(qt / "bin"), str(sdk / "Tools/mingw530_32/bin"), environment["PATH"]]
    )
    environment["QT_PLUGIN_PATH"] = str(qt / "plugins")
    environment["QT_QPA_PLATFORM"] = "offscreen"
    proc = subprocess.run(
        [str(qa_exe.resolve())],
        cwd=folder,
        env=environment,
        timeout=70,
        input=(json.dumps(payload) + "\n").encode(),
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert proc.returncode == 0, f"Native QA failed at step {proc.returncode:#x}"
    lines = proc.stdout.splitlines()
    assert len(lines) == 2 and lines[0].startswith(b"REPORT ")
    assert lines[1].startswith(b"CHECK account=ok payroll_status=ok can_send=")
    assert cloud["access_token"].encode() not in proc.stdout + proc.stderr
    event = json.loads(lines[0][7:])
    event_id = event["event_id"]
    assert re.fullmatch("[a-f0-9]{32}", event_id)
    assert event["customer_id"] == "qa-customer" and event["kind"] == "smart-tax"
    assert event["file"] == event_id + ".html" and len(lines[0]) < 16384
    assert (folder / (event_id + ".json")).read_bytes() == lines[0][7:]
    report = (folder / event["file"]).read_text(encoding="utf-8")
    assert "股权" in report and cloud["access_token"] not in report
    assert len(list(folder.glob("*.json"))) == len(list(folder.glob("*.html"))) == 1
    return lines[1].decode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--exe",
        type=Path,
        default=Path(__file__).resolve().parents[2] / ".dev-state/tax-embedded-check.exe",
    )
    args = parser.parse_args()
    token = secrets.token_urlsafe(48)
    calls = []

    class Status(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            calls.append(self.path)
            if (
                self.path != "/api/v2/payroll-mail/status"
                or self.headers.get("Authorization") != "Bearer " + token
            ):
                self.send_error(403)
                return
            ready = len(calls) == 2
            data = json.dumps(
                {
                    "apiVersion": 1,
                    "senderState": "ready" if ready else "unconfigured",
                    "available": ready,
                    "canSend": ready,
                    "senderAddress": "qa@example.invalid" if ready else "",
                    "senderRevision": "1",
                    "limits": {
                        "maxItems": 100,
                        "maxAttachmentBytes": 1048576,
                        "maxBatchBytes": 10485760,
                        "controlJsonBytes": 16384,
                        "maxItemMetadataBytes": 16384,
                    },
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with HTTPServer(("127.0.0.1", 0), Status) as server, tempfile.TemporaryDirectory() as tmp:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            cloud = {
                "origin": f"http://127.0.0.1:{server.server_port}",
                "access_token": token,
                "expires_at": int(time.time()) + 300,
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
            }
            for expected in ("false", "true"):
                folder = Path(tmp) / expected
                folder.mkdir()
                result = run(args.exe, cloud, folder)
                assert result.endswith("can_send=" + expected)
                print(result, "report=ok dedup=ok isolation=ok expiry=ok")
            assert calls == ["/api/v2/payroll-mail/status"] * 2
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
