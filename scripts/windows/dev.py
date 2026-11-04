"""Windows development commands with process-local isolation from installed Octop."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHON = ROOT / ".venv/Scripts/python.exe"
STATE = ROOT / ".dev-state"
PROCESSES = STATE / "processes.json"
PORTS = {"backend": 8089, "frontend": 5174}
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def environment() -> dict[str, str]:
    from octop.infra.utils.workspace_location import (
        SYSTEM_FILES_DIRNAME,
        user_downloads_directory,
    )

    # Resolve the real Known Folder before the child receives an isolated profile.
    workspaces = user_downloads_directory() / SYSTEM_FILES_DIRNAME
    env = {key: value for key, value in os.environ.items() if not key.startswith("OCTOP_")}
    for key in ("PYTHONHOME", "PYTHONPATH"):
        env.pop(key, None)
    home = ROOT / ".dev-home"
    home.mkdir(exist_ok=True)
    STATE.mkdir(exist_ok=True)
    if PYTHON.is_file():
        # WindowsApps may expose a non-working python3.exe before any interpreter.
        # Keep the alias in our process-local tool path, using the same venv.
        alias = ROOT / ".tools/bin/python3.cmd"
        alias.parent.mkdir(parents=True, exist_ok=True)
        command = f'@echo off\nchcp 65001 >nul\n"{PYTHON}" %*\n'
        if not alias.exists() or alias.read_text(encoding="utf-8") != command:
            alias.write_text(command, encoding="utf-8")
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        OCTOP_HOME=str(ROOT / ".dev-data"),
        OCTOP_WORKSPACES_DIR=str(workspaces),
        OCTOP_ENABLE_API_DOCS="true",
        OCTOP_DEFAULT_TIMEZONE="Asia/Shanghai",
        OCTOP_REQUIRE_SETUP_PASSWORD="false",
        OCTOP_COMPANY_MODEL_FILE=str(ROOT / ".dev-home/company-model.json"),
        VIRTUAL_ENV=str(ROOT / ".venv"),
        KXCZ_NODE_RUNTIME=str(ROOT / ".tools/company-node"),
        PYTHONNOUSERSITE="1",
        VITE_API_PORT="8089",
        VITE_DEV_PORT="5174",
        VITE_HMR_CLIENT_PORT="5174",
        GOPATH=str(ROOT / ".tools/go-path"),
        GOMODCACHE=str(ROOT / ".tools/go-mod"),
        GOCACHE=str(ROOT / ".tools/go-cache"),
        GOBIN=str(ROOT / ".tools/bin"),
        GOTOOLCHAIN="local",
        GOPROXY="https://goproxy.cn,https://proxy.golang.org,direct",
        GOMAXPROCS="2",
        GOFLAGS="-p=2",
    )
    env["PATH"] = os.pathsep.join(
        [
            str(ROOT / ".venv/Scripts"),
            str(ROOT / ".tools/bin"),
            str(ROOT / ".tools/go/bin"),
            *(
                [str(Path(shutil.which("git") or "").parent.parent / "bin")]
                if (Path(shutil.which("git") or "").parent.parent / "bin/bash.exe").is_file()
                else []
            ),
            env.get("PATH", ""),
        ]
    )
    return env


def read_url(url: str) -> bytes:
    with HTTP.open(url, timeout=3) as response:
        return response.read()


def ready(port: int, api: bool = False) -> bool:
    try:
        body = read_url(
            f"http://127.0.0.1:{port}/api/health" if api else f"http://127.0.0.1:{port}/"
        )
        return bool(json.loads(body).get("ok")) if api else bool(body)
    except (OSError, urllib.error.URLError, ValueError):
        return False


def saved_processes() -> dict[str, int]:
    return json.loads(PROCESSES.read_text()) if PROCESSES.exists() else {}


def owned_process(pid: int) -> bool:
    command = (
        f"Get-CimInstance Win32_Process -Filter 'ProcessId = {int(pid)}' | "
        "Select-Object -ExpandProperty CommandLine"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", command],
        capture_output=True,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return str(ROOT).lower() in result.stdout.lower()


def stop() -> None:
    for name, pid in saved_processes().items():
        if owned_process(pid):
            subprocess.run(
                ["taskkill.exe", "/PID", str(pid), "/T", "/F"],
                check=True,
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            print(f"Stopped development {name} (PID {pid}).")
    PROCESSES.unlink(missing_ok=True)


def status() -> bool:
    running = True
    records = saved_processes()
    for name, port in PORTS.items():
        healthy = ready(port, api=name == "backend")
        tracked = name in records and owned_process(records[name])
        running = running and healthy and tracked
        print(f"{name}: {'ready' if healthy and tracked else 'stopped'} http://127.0.0.1:{port}")
    print(f"Development data: {ROOT / '.dev-data'}")
    print("Setup: administrator -> model; local storage is prepared automatically.")
    return running


def start() -> None:
    if PROCESSES.exists():
        if status():
            return
        raise RuntimeError("Stale development process state. Run dev.cmd stop, then start again.")
    for port in PORTS.values():
        with socket.socket() as connection:
            if connection.connect_ex(("127.0.0.1", port)) == 0:
                raise RuntimeError(f"Port {port} is occupied; no existing service was stopped.")
    env = environment()
    node = shutil.which("node", path=env["PATH"])
    if not node:
        raise RuntimeError("Node.js 24 is required.")
    commands = {
        "backend": (
            [str(PYTHON), "-m", "octop", "run", "--host", "127.0.0.1", "--port", "8089"],
            ROOT,
        ),
        "frontend": (
            [
                node,
                str(ROOT / "dashboard/node_modules/vite/bin/vite.js"),
                "--host",
                "127.0.0.1",
                "--port",
                "5174",
                "--strictPort",
            ],
            ROOT / "dashboard",
        ),
    }
    processes: dict[str, int] = {}
    try:
        for name, (command, cwd) in commands.items():
            with (STATE / f"{name}.log").open("ab") as log:
                process = subprocess.Popen(
                    command,
                    cwd=cwd,
                    env=env,
                    stdout=log,
                    stderr=log,
                    creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
                )
            processes[name] = process.pid
            PROCESSES.write_text(json.dumps(processes), encoding="utf-8")
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if ready(8089, api=True) and ready(5174):
                proxied = json.loads(read_url("http://127.0.0.1:5174/api/health"))
                direct = json.loads(read_url("http://127.0.0.1:8089/api/health"))
                if proxied["started_at"] != direct["started_at"]:
                    raise RuntimeError("Frontend is connected to a different backend.")
                status()
                return
            time.sleep(1)
        raise RuntimeError(f"Development startup timed out. Inspect logs in {STATE}.")
    except BaseException:
        stop()
        raise


def checked(command: list[str], cwd: Path = ROOT, *, test_process: bool = False) -> None:
    print("Running: " + " ".join(command), flush=True)
    env = environment()
    if test_process:
        # Test fixtures own their HOME, config and database. Runtime settings
        # (especially OCTOP_HOME and company credentials) must not leak into them.
        env = {key: value for key, value in env.items() if not key.startswith("OCTOP_")}
    subprocess.run(command, cwd=cwd, env=env, check=True)


def check(format_files: bool) -> None:
    uv = shutil.which("uv")
    npm = shutil.which("npm.cmd")
    if not uv or not npm:
        raise RuntimeError("uv and npm must be available on PATH.")
    prefix = [uv, "run", "--frozen", "--no-sync"]
    if format_files:
        checked([*prefix, "ruff", "check", "--fix", "src", "tests"])
        checked([*prefix, "ruff", "format", "src", "tests"])
        checked([npm, "run", "format"], ROOT / "dashboard")
    checked([*prefix, "ruff", "check", "src", "tests"])
    checked([*prefix, "ruff", "format", "--check", "src", "tests"])
    checked([*prefix, "mypy", "src/octop"])
    checked([*prefix, "pytest", "-n", "2", "-m", "not live"], test_process=True)
    go = str(ROOT / ".tools/go/bin/go.exe")
    checked([go, "test", "./..."], ROOT / "desktop/src")
    checked([go, "build", "-o", str(STATE / "KXCZ-dev.exe"), "."], ROOT / "desktop/src")
    checked([npm, "run", "build"], ROOT / "dashboard")


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else "status"
    if action == "start":
        start()
    elif action == "stop":
        stop()
    elif action == "status":
        raise SystemExit(0 if status() else 1)
    elif action == "cli":
        checked([str(PYTHON), "-m", "octop", *sys.argv[2:]])
    elif action == "company-model":
        checked([str(PYTHON), str(ROOT / "scripts/windows/configure_company_model.py")])
    elif action == "check":
        check("--format" in sys.argv[2:])
    elif action == "desktop":
        if not status():
            raise RuntimeError("Run dev.cmd start before opening the desktop shell.")
        go = ROOT / ".tools/go/bin/go.exe"
        env = environment()
        env["OCTOP_DESKTOP_URL"] = "http://127.0.0.1:5174"
        subprocess.run([str(go), "run", "."], cwd=ROOT / "desktop/src", env=env, check=True)
    else:
        raise RuntimeError(
            "Usage: dev.cmd start|stop|status|cli <args>|company-model|check [--format]|desktop"
        )


if __name__ == "__main__":
    main()
