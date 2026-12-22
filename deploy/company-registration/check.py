"""Offline checks of the shipped files. Optional real Nginx uses a loopback 204 stub."""
from __future__ import annotations

import argparse
import http.client
import json
import os
import posixpath
import re
import shlex
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
MAPS = (HERE / "http-maps.conf.example").read_text(encoding="utf-8")
SERVER = (HERE / "server-gate.conf.example").read_text(encoding="utf-8")
HOST = "invite.test.invalid"
WEB = {"Sec-Fetch-Site": "same-origin", "Origin": "https://" + HOST}
VERSION = "X-KXCZ-App-Version"


def require(ok, context):
    if not ok:
        raise AssertionError(context)


def parse_maps():
    # Only handle this template's subset, in file order. Do not emulate a server.
    maps = []
    for line in MAPS.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line == "}":
            continue
        if line.startswith("map "):
            _, source, name, brace = shlex.split(line)
            require(brace == "{", line)
            rules = []
            maps.append((source, name[1:], rules))
        else:
            require(line.endswith(";"), line)
            match, value = shlex.split(line[:-1])
            rules.append((match, value))
    require(len(maps) == 4, "Unexpected map count")
    return maps


def evaluate(maps, method, target, headers):
    route = posixpath.normpath("/" + unquote(target.split("?", 1)[0]).lstrip("/"))
    fields = {"request_method": method, "uri": route}
    for name, value in headers.items():
        fields["http_" + name.lower().replace("-", "_")] = value
    for source, name, rules in maps:
        key = re.sub(r"\$(\w+)", lambda m: fields[m[1]], source)
        literal = {k.lower(): v for k, v in rules if not k.startswith("~")}
        result = literal.get(key.lower())
        if result is None:
            result = next((v for k, v in rules if k.startswith("~") and re.search(k[1:], key)),
                          literal["default"])
        fields[name] = result
    return 426 if fields["kxcz_require_upgrade"] == "1" else 204


def cases():
    def case(route, status, version="", browser=None):
        method, path = route.split()
        headers = {"Host": HOST, VERSION: version, "Sec-Fetch-Site": "", "Origin": ""}
        headers.update(browser or {})
        return method, path, headers, status

    protected = [
        "POST /api/company-auth/" + path for path in (
            "register", "phone-code", "login", "inspect", "activity", "membership",
            "password-reset", "password", "logout", "models", "model-credentials",
            "members/list", "members/create", "members/update", "members/password",
            "invitation/preview", "invitation/register", "future-action",
        )
    ] + [
        "GET /api/company-content/" + path for path in (
            "latest", "changes?version=1.0.7", "releases", "release", "download",
        )
    ] + [
        "GET /api/company-auth/registration", "GET /api/company-auth/models",
        "POST /api/auth/phone-code", "POST /api/auth/register",
        "POST /api/auth/company-password-reset", "POST /api/auth/company-invitation/register",
        "POST /api/auth/company-invitation/preview", "GET /api/company-models/client",
        "GET /api/company-members", "PATCH /api/company-members",
        "POST /api/company-members/membership", "GET /api/company-auth/model-usage",
        "GET /api/company-content/receipt", "POST /api/company-auth/model-usage/extra",
        "POST /api/company-auth/login/?app_version=9.9.9", "POST /api/company-auth/%6Cogin",
        "POST /api//company-auth/login", "POST /api/company-auth/invitation/../login",
    ]
    for route in protected:
        for value in ("", "1.0.5", "1.0.6", "1.0.10"):
            yield case(route, 204 if value in ("1.0.6", "1.0.10") else 426, value)
    for value in ("1.0.7", "1.0.99", "1.1.0", "1.10.0", "2.0.0", "10.0.0"):
        yield case("POST /api/company-auth/login", 204, value)
    for value in ("0.99.999", "1.0.0", "01.0.6", "1.0.06", "1.0", "1.0.6.1",
                  "1.0.6-rc1", "v1.0.6", "1x0x9", "1.0.5, 1.0.7", "release"):
        yield case("POST /api/company-auth/model-credentials", 426, value)
    for route in (
        "GET /api/company-program/latest?platform=windows-amd64",
        "GET /api/company-program/release", "GET /api/company-program/download?build=test",
        "POST /api/company-program/receipt", "POST /api/company-auth/model-usage",
        "POST /api/company-content/receipt", "POST /api/company-auth/invitation/installer",
        "GET /company-invite", "GET /api/auth/registration", "GET /api/setup/status",
        "POST /api/auth/login", "GET /api/auth/me", "GET /api/auth/captcha",
        "GET /api/company-accounts", "POST /api/company-models/keys/search",
        "GET /api/content-admin/releases", "GET /api/company-program/admin",
    ):
        for value in ("", "1.0.5", "1.0.6"):
            yield case(route, 204, value)
    for route in (
        "POST /api/auth/phone-code", "POST /api/company-auth/invitation/register",
        "POST /api/company-auth/invitation/preview",
    ):
        yield case(route, 204, browser=WEB)
        yield case(route, 426, "1.0.5", WEB)
        yield case(route, 426, browser={**WEB, "Origin": "https://other.test.invalid"})
        yield case(route, 426, browser={**WEB, "Sec-Fetch-Site": "cross-site"})
        yield case(route, 426, browser={**WEB, "Origin": "http://" + HOST})
    for route in ("POST /api/auth/register", "POST /api/company-auth/register",
                  "POST /api/company-auth/login", "POST /api/company-auth/model-credentials",
                  "POST /api/company-auth/phone-code", "POST /api/company-auth/membership"):
        yield case(route, 426, browser=WEB)


def verify_payload(payload):
    error = json.loads(payload)["error"]
    require(error["code"] == "COMPANY_CLIENT_UPGRADE_REQUIRED", "client error code")
    require(error["details"]["minimum_version"] == "1.0.6", "version floor")


def check_static(matrix):
    maps = parse_maps()
    for method, path, headers, expected in matrix:
        actual = evaluate(maps, method, path, headers)
        require(actual == expected, (method, path, headers, expected, actual))
    require("if ($kxcz_require_upgrade) { return 419; }" in SERVER, "gate missing")
    require("error_page 419 = @kxcz_upgrade_response;" in SERVER, "error handler missing")
    verify_payload(re.search(r"return 426 '([^']+)';", SERVER)[1])
    print(f"Template maps and JSON contract: {len(matrix)}/{len(matrix)} passed")


def check_nginx(binary, matrix):
    executable = shutil.which(binary)
    if not executable:
        raise SystemExit("Cannot run Nginx test: executable not found")
    with tempfile.TemporaryDirectory(prefix="kxcz-gate-") as tmp:
        base = Path(tmp)
        (base / "logs").mkdir()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        (base / "maps.conf").write_text(MAPS, encoding="utf-8")
        (base / "gate.conf").write_text(SERVER, encoding="utf-8")
        config = """
daemon off;
master_process off;
worker_processes 1;
error_log stderr warn;
pid test.pid;
events { worker_connections 64; }
http {
    access_log off;
    client_body_temp_path body;
    proxy_temp_path proxy;
    fastcgi_temp_path fastcgi;
    uwsgi_temp_path uwsgi;
    scgi_temp_path scgi;
    include maps.conf;
    server {
        listen 127.0.0.1:PORT;
        server_name invite.test.invalid;
        include gate.conf;
        location / { return 204; }
    }
}
"""
        # The native Windows port uses a master and one worker. Signal that
        # specific master via the temporary prefix instead of orphaning its worker.
        if os.name == "nt":
            config = config.replace("master_process off;", "master_process on;")
        (base / "test.conf").write_text(config.replace("PORT", str(port)), encoding="utf-8")
        cmd = [executable, "-p", base.as_posix() + "/", "-c", "test.conf"]
        subprocess.run([*cmd, "-t"], cwd=tmp, check=True, timeout=10)
        process = subprocess.Popen(cmd, cwd=tmp,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            for _ in range(80):
                require(process.poll() is None, "Nginx exited at startup")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                raise RuntimeError("Nginx did not listen")
            for method, path, headers, expected in matrix:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                try:
                    conn.request(method, path, headers={k: v for k, v in headers.items() if v})
                    response = conn.getresponse()
                    payload = response.read()
                    require(response.status == expected,
                            (method, path, headers, expected, response.status))
                    if expected == 426:
                        verify_payload(payload)
                        require(response.getheader("Cache-Control") == "no-store", "cache")
                        require(response.headers.get_content_type() == "application/json", "type")
                finally:
                    conn.close()
        finally:
            if process.poll() is None:
                if os.name == "nt":
                    require(int((base / "test.pid").read_text().strip()) == process.pid,
                            "refused to signal any other process")
                    subprocess.run([*cmd, "-s", "quit"], cwd=tmp, check=True, timeout=10)
                else:
                    process.terminate()
                process.wait(timeout=10)
        print(f"Nginx loopback: {len(matrix)}/{len(matrix)} passed")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--nginx", nargs="?", const="nginx", help="test a local Nginx binary")
    args = cli.parse_args()
    matrix = list(cases())
    check_static(matrix)
    if args.nginx:
        check_nginx(args.nginx, matrix)
    else:
        print("Nginx -t and loopback tests not run. Supply --nginx to run both.")
