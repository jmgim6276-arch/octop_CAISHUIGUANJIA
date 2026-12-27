"""A transient Windows reader must not break publication of a complete content tree."""

import os
import threading

import pytest

from octop.infra.content import storage
from octop.infra.content.catalog import ContentError


def test_large_tree_preserves_every_member_and_empty_file(tmp_path):
    files = {f"资料/{i % 9}/文件{i}.txt": str(i).encode() for i in range(155)}
    files["资料/空.txt"] = b""
    destination = tmp_path / "published"
    storage.atomic_new_tree(destination, files)
    assert {rel: (destination / rel).read_bytes() for rel in files} == files


def test_large_tree_rejects_traversal_in_later_batch(tmp_path):
    files = {f"skills/{i}.txt": b"verified" for i in range(180)}
    files["../escape"] = b"forbidden"
    destination = tmp_path / "published"
    with pytest.raises(ContentError):
        storage.atomic_new_tree(destination, files)
    assert not destination.exists()
    assert not list(tmp_path.rglob("escape"))


def test_large_tree_does_not_publish_after_a_writer_error(tmp_path, monkeypatch):
    original = storage._write_entry
    failed = threading.Event()

    def write(entry):
        if entry[0].name == "132.txt":
            failed.set()
            raise PermissionError("cannot write")
        original(entry)

    monkeypatch.setattr(storage, "_write_entry", write)
    destination = tmp_path / "published"
    with pytest.raises(PermissionError, match="cannot write"):
        storage.atomic_new_tree(destination, {f"skills/{i}.txt": b"verified" for i in range(180)})
    assert failed.is_set()
    assert not destination.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows inherited directory permissions")
def test_published_tree_preserves_parent_reader_access(tmp_path):
    import ntsecuritycon
    import win32security

    # Model Program Files: the installed parent admits ordinary readers. Moving
    # content out of mkdtemp must not replace that policy with OWNER RIGHTS only
    # (the owner of an elevated install is Administrators, not its normal user).
    parent = tmp_path / "public-releases"
    parent.mkdir()
    world = win32security.CreateWellKnownSid(win32security.WinWorldSid)
    security = win32security.GetNamedSecurityInfo(
        str(parent), win32security.SE_FILE_OBJECT, win32security.DACL_SECURITY_INFORMATION
    )
    acl = security.GetSecurityDescriptorDacl()
    acl.AddAccessAllowedAceEx(
        win32security.ACL_REVISION,
        win32security.OBJECT_INHERIT_ACE | win32security.CONTAINER_INHERIT_ACE,
        ntsecuritycon.FILE_GENERIC_READ | ntsecuritycon.FILE_GENERIC_EXECUTE,
        world,
    )
    win32security.SetNamedSecurityInfo(
        str(parent),
        win32security.SE_FILE_OBJECT,
        win32security.DACL_SECURITY_INFORMATION,
        None,
        None,
        acl,
        None,
    )
    destination = parent / "1.0.0"
    storage.atomic_new_tree(destination, {"source/skill.txt": b"verified public content"})
    for item in (destination, destination / "source", destination / "source/skill.txt"):
        dacl = win32security.GetNamedSecurityInfo(
            str(item), win32security.SE_FILE_OBJECT, win32security.DACL_SECURITY_INFORMATION
        ).GetSecurityDescriptorDacl()
        readers = [
            dacl.GetAce(index)
            for index in range(dacl.GetAceCount())
            if dacl.GetAce(index)[2] == world
        ]
        assert readers, f"ordinary users lost access to published {item.name}"
        assert all(ace[0][1] & win32security.INHERITED_ACE for ace in readers)
        assert all(ace[1] & ntsecuritycon.FILE_READ_DATA for ace in readers)
        assert not any(ace[1] & ntsecuritycon.FILE_WRITE_DATA for ace in readers)


@pytest.mark.skipif(os.name != "nt", reason="Windows denies directory rename with open readers")
def test_new_tree_waits_for_temporary_windows_reader(tmp_path, monkeypatch):
    original = storage.write_new_tree
    readers = []
    timers = []

    def scanned_write(root, files):
        original(root, files)
        reader = (root / "skill.txt").open("rb")
        readers.append(reader)
        timer = threading.Timer(0.2, reader.close)
        timers.append(timer)
        timer.start()

    monkeypatch.setattr(storage, "write_new_tree", scanned_write)
    destination = tmp_path / "published"
    try:
        storage.atomic_new_tree(destination, {"skill.txt": b"verified content"})
        assert (destination / "skill.txt").read_bytes() == b"verified content"
    finally:
        for timer in timers:
            timer.join()
        for reader in readers:
            reader.close()


def test_new_tree_never_replaces_existing_release(tmp_path):
    destination = tmp_path / "published"
    destination.mkdir()
    (destination / "skill.txt").write_bytes(b"original")
    with pytest.raises(ContentError, match="already exists"):
        storage.atomic_new_tree(destination, {"skill.txt": b"replacement"})
    assert (destination / "skill.txt").read_bytes() == b"original"


def test_new_tree_reports_permanent_permission_error(tmp_path, monkeypatch):
    from pathlib import Path

    def denied(self, target):
        raise PermissionError("publication denied")

    monkeypatch.setattr(Path, "rename", denied)
    destination = tmp_path / "published"
    with pytest.raises(PermissionError, match="publication denied"):
        storage.atomic_new_tree(destination, {"skill.txt": b"verified content"})
    assert not destination.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows sharing errors")
@pytest.mark.parametrize("winerror", [5, 32, 33])
def test_replacing_shared_metadata_retries_windows_readers(tmp_path, monkeypatch, winerror):
    destination = tmp_path / "shared.json"
    destination.write_bytes(b"previous")
    replace = os.replace
    calls = []
    delays = []

    def locked_once(temp, target):
        calls.append(temp)
        assert temp.read_bytes() == b"new" and target.read_bytes() == b"previous"
        if len(calls) == 1:
            raise PermissionError(13, "transient reader", str(temp), winerror)
        replace(temp, target)

    monkeypatch.setattr(storage.os, "replace", locked_once)
    monkeypatch.setattr(storage.time, "sleep", delays.append)
    storage.atomic_bytes(destination, b"new")
    assert len(calls) == 2 and calls[0] == calls[1] and delays == [0.05]
    assert destination.read_bytes() == b"new" and not calls[0].exists()


def test_failed_metadata_replace_preserves_old_file_and_removes_temporary(tmp_path, monkeypatch):
    destination = tmp_path / "shared.json"
    destination.write_bytes(b"previous")
    waits = []

    def denied(temp, target):
        raise PermissionError(13, "persistent reader", str(temp), 5)

    monkeypatch.setattr(storage.os, "replace", denied)
    monkeypatch.setattr(storage.time, "sleep", waits.append)
    with pytest.raises(PermissionError, match="persistent reader"):
        storage.atomic_bytes(destination, b"new")
    assert len(waits) == (6 if os.name == "nt" else 0) and sum(waits) < 3
    assert destination.read_bytes() == b"previous" and list(tmp_path.iterdir()) == [destination]


@pytest.mark.skipif(os.name != "nt", reason="Windows sharing error retry contract")
def test_new_tree_stops_retrying_a_persistent_windows_reader(tmp_path, monkeypatch):
    from pathlib import Path

    attempts = []
    waits = []

    def denied(self, target):
        attempts.append(target)
        raise PermissionError(13, "reader still active", str(self), 5)

    monkeypatch.setattr(Path, "rename", denied)
    monkeypatch.setattr(storage.time, "sleep", waits.append)
    destination = tmp_path / "published"
    with pytest.raises(PermissionError, match="reader still active"):
        storage.atomic_new_tree(destination, {"skill.txt": b"verified content"})
    assert len(attempts) == 7
    assert sum(waits) < 3
    assert not destination.exists()
