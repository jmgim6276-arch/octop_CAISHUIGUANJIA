"""List documents from existing, accessible chat snapshots only."""

from pathlib import Path
from typing import Any

from octop.infra.agents.threads.conversations import CONVERSATION_SCOPE
from octop.infra.agents.threads.deliverables import TurnDeliverables
from octop.infra.db.pool import DatabasePool


def delivery_page(
    db: DatabasePool,
    profile: Path,
    *,
    user_id: int,
    is_admin: bool,
    q: str = "",
    offset: int = 0,
    limit: int = 20,
) -> dict[str, Any]:
    folder = profile / "chat-deliverables"
    if not folder.is_dir() or folder.is_symlink() or folder.is_junction():
        return {"rows": [], "total": 0}
    available = {path.name for path in folder.iterdir()}
    with db.connect() as conn:
        threads = conn.execute(
            f"""SELECT t.agent_id, t.thread_id, t.title, a.name AS agent_name
              FROM threads t JOIN agents a ON a.agent_id=t.agent_id
              WHERE {CONVERSATION_SCOPE}""",
            (user_id, user_id, int(is_admin)),
        ).fetchall()
    search = q.strip().casefold()
    files: list[dict[str, Any]] = []
    for row in threads:
        snapshots = TurnDeliverables(profile, row["thread_id"])
        if snapshots.directory.name not in available:
            continue
        groups: dict[str, list[dict[str, Any]]] = {}
        for version in snapshots.versions():
            if search and not any(
                search in (value or "").casefold()
                for value in (version["name"], row["title"], row["agent_name"])
            ):
                continue
            groups.setdefault(version["path"], []).append(version)
        for versions in groups.values():
            files.append({**dict(row), "latest": versions[0], "older": versions[1:]})
    files.sort(
        key=lambda f: (f["latest"]["modified"], f["thread_id"], f["latest"]["id"]), reverse=True
    )
    return {"rows": files[offset : offset + limit], "total": len(files)}
