from pathlib import Path

import pytest

from octop.infra.agents.threads.deliverables import (
    TurnDeliverables,
    declared_script_outputs,
    output_path,
    output_stamps,
)


def test_snapshot_survives_overwrite_and_stays_private(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    file = workspace / "outputs" / "报告.md"
    file.parent.mkdir(parents=True)
    file.write_text("first")
    turn = TurnDeliverables(tmp_path, "thread-a")
    original = turn.capture(workspace, "outputs/报告.md", "receipt-1", created=True)
    file.write_text("final")
    replacement = turn.capture(workspace, "outputs/报告.md", "receipt-2", created=False)
    assert original and replacement
    first = turn.get(original["id"])
    second = turn.get(replacement["id"])
    assert first and first[1].read_text() == "first"
    assert second and second[1].read_text() == "final"
    assert replacement["kind"] == "updated"
    assert TurnDeliverables(tmp_path, "another-thread").get(original["id"]) is None


@pytest.mark.parametrize(
    "raw",
    [
        "inbound/a.csv",
        "outputs/../a.csv",
        "outputs/a.csv:secret",
        "outputs/exe.cmd",
        "outputs/CON.csv",
        "//server/share/a.csv",
    ],
)
def test_reject_non_deliverables(tmp_path: Path, raw: str) -> None:
    assert output_path(tmp_path, raw) is None


def test_legacy_script_only_observes_declared_directory(tmp_path: Path) -> None:
    scope = declared_script_outputs(
        'python scripts/report.py --input inbound/x.json --output-dir "outputs/本轮 报告"'
    )
    assert scope == ("outputs/本轮 报告", True)
    assert declared_script_outputs("python report.py --output-dir outputs") is None
    assert declared_script_outputs("python report.py --output-dir /outputs/test") is None
    assert declared_script_outputs("python report.py --output-dir outputs/test | printer") is None
    directory = tmp_path / scope[0]
    directory.mkdir(parents=True)
    (directory.parent / "previous.csv").write_text("old")
    (directory / "current.csv").write_text("new")
    assert set(output_stamps(tmp_path, *scope)) == {"outputs/本轮 报告/current.csv"}


def test_routes_check_thread_owner_and_native_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from fastapi import HTTPException
    from starlette.requests import Request

    from octop.api.routers.chat.history import (
        download_deliverable,
        open_deliverable,
    )
    from octop.infra.errors import OctopError

    server = MagicMock()
    server.services.paths.root = tmp_path
    server.app_runtime.agent_registry.get_row.return_value = SimpleNamespace(user_id=1, is_shared=1)
    server.app_runtime.gateway.thread_registry.get_thread.return_value = SimpleNamespace(
        agent_id="a", user_id=1
    )
    writer = SimpleNamespace(id=1, is_admin=False)
    other = SimpleNamespace(id=2, is_admin=False)
    out = tmp_path / "ws/outputs/sample.csv"
    out.parent.mkdir(parents=True)
    out.write_text("a,b")
    item = TurnDeliverables(tmp_path, "thread").capture(
        tmp_path / "ws", "outputs/sample.csv", "c", created=True
    )
    assert item
    assert download_deliverable("a", "thread", item["id"], writer, server).filename == "示例.csv"
    with pytest.raises(OctopError):
        download_deliverable("a", "thread", item["id"], other, server)
    with pytest.raises(HTTPException) as denied:
        open_deliverable(
            "a",
            "thread",
            item["id"],
            Request({"type": "http", "client": ("192.0.2.1", 1234)}),
            writer,
            server,
        )
    assert denied.value.status_code == 403

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from octop.api.deps import current_user, get_server
    from octop.api.routers.chat.history import router

    api = FastAPI()
    api.include_router(router)
    api.dependency_overrides[current_user] = lambda: writer
    api.dependency_overrides[get_server] = lambda: server
    with TestClient(api) as client:
        url = "/agents/a/threads/thread/deliverables"
        download = client.get(url + "/" + item["id"])
        assert download.content == b"a,b"
        from urllib.parse import unquote

        assert "示例.csv" in unquote(download.headers["content-disposition"])
        reading = url + "/" + item["id"] + "/reading"
        page = client.get(reading)
        assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
        assert 'name="kxcz-reading"' in page.text and "<table" in page.text
        assert "示例-阅读版.html" in unquote(page.headers["content-disposition"])
        assert "sandbox" in page.headers["content-security-policy"]
        assert "no-store" in page.headers["cache-control"]
        assert client.get(url + "/" + "0" * 64 + "/reading").status_code == 404
        from octop.api.routers.chat.history import download_reading

        with pytest.raises(OctopError):
            download_reading("a", "thread", item["id"], other, server)
        assert out.read_bytes() == b"a,b" and item["path"] == "outputs/sample.csv"
    import os

    if os.name == "nt":
        monkeypatch.setenv("OCTOP_DESKTOP_PROFILE_ID", "test")
        opened = MagicMock()
        monkeypatch.setattr(os, "startfile", opened)
        open_deliverable(
            "a",
            "thread",
            item["id"],
            Request({"type": "http", "client": ("127.0.0.1", 1234)}),
            writer,
            server,
        )
        opened_path, action = opened.call_args.args
        assert action == "open" and opened_path.read_text() == "a,b"
        assert opened_path.name == "示例.csv"
        assert opened_path.parent.parent == tmp_path / "opened-deliverables"
