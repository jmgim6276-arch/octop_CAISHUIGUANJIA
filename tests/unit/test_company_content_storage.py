"""A transient Windows reader must not break publication of a complete content tree."""

import os
import threading

import pytest

from octop.infra.content import storage
from octop.infra.content.catalog import ContentError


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
