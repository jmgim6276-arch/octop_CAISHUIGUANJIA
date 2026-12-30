import sqlite3
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

from octop.infra.agents.threads.deliverables import TurnDeliverables
from octop.infra.agents.threads.delivery_page import delivery_page


def test_my_files_versions_and_revoked_expert(tmp_path: Path) -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    db = SimpleNamespace(connect=lambda: nullcontext(conn))
    conn.executescript("""
    CREATE TABLE agents (agent_id TEXT, user_id INTEGER, is_shared INTEGER, name TEXT);
    CREATE TABLE threads (thread_id TEXT, agent_id TEXT, user_id INTEGER, title TEXT);
    INSERT INTO agents VALUES ('a',1,0,'财务'),('b',2,1,'税务');
    INSERT INTO threads VALUES ('mine','a',1,'季度'),('shared','b',1,'年报'),('other','b',2,'私人');
    """)
    doc = tmp_path / "outputs" / "报告.md"
    doc.parent.mkdir()
    for thread in ("mine", "shared", "other", "orphan"):
        store = TurnDeliverables(tmp_path, thread)
        for idx in (1, 2):
            doc.write_text(str(idx))
            assert store.capture(tmp_path, "outputs/报告.md", str(idx), created=idx == 1)
    page = delivery_page(db, tmp_path, user_id=1, is_admin=False)
    assert page["total"] == 2
    assert {row["thread_id"] for row in page["rows"]} == {"mine", "shared"}
    assert all(len(row["older"]) == 1 and "digest" not in row["latest"] for row in page["rows"])
    assert delivery_page(db, tmp_path, user_id=2, is_admin=True)["total"] == 1
    assert delivery_page(db, tmp_path, user_id=1, is_admin=False, q="税务")["total"] == 1
    assert (
        len(
            delivery_page(db, tmp_path, user_id=1, is_admin=False, q="报告", limit=1, offset=1)[
                "rows"
            ]
        )
        == 1
    )
    conn.execute("UPDATE agents SET is_shared=0")
    assert delivery_page(db, tmp_path, user_id=1, is_admin=False)["total"] == 1
    assert delivery_page(db, tmp_path, user_id=1, is_admin=True)["total"] == 2
    conn.close()


def test_broken_manifests_do_not_hide_other_files(tmp_path: Path) -> None:
    doc = tmp_path / "outputs" / "file.md"
    doc.parent.mkdir()
    doc.write_text("OK")
    store = TurnDeliverables(tmp_path, "mine")
    entry = store.capture(tmp_path, "outputs/file.md", "ok", created=True)
    assert entry
    directory = store.directory / "entries" / entry["id"][:32]
    (directory / ("0" * 32 + ".json")).write_text("{bad json")
    assert len(store.versions()) == 1
    assert store.get(entry["id"][:32] + "0" * 32) is None
    (directory / (entry["id"][32:] + ".json")).write_text("[]")
    assert not store.versions()
    assert store.get(entry["id"]) is None


def test_localized_download_keeps_source_extension(tmp_path: Path) -> None:
    import json

    store = TurnDeliverables(tmp_path, "mine")
    doc = tmp_path / "outputs" / "report.md"
    doc.parent.mkdir()
    doc.write_text("2026")
    entry = store.capture(tmp_path, "outputs/report.md", "ok", created=True)
    assert entry
    manifest = store.directory / "entries" / entry["id"][:32] / (entry["id"][32:] + ".json")
    values = json.loads(manifest.read_bytes())
    for name in ("报告.md", "../报告.md", "报告.exe"):
        manifest.write_text(json.dumps({**values, "name": name}))
        assert bool(store.get(entry["id"])) == (name == "报告.md")
