"""Read-only ownership snapshot for a user's personal-data export."""

from __future__ import annotations

from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos.customers import CustomerRepo
from octop.infra.utils.thread_artifact import parse_thread_artifacts


class PersonalExportRepo:
    def __init__(self, db: DatabasePool) -> None:
        self.db = db

    def inventory(self, user_id: int) -> dict[str, Any] | None:
        # Explicit projections exclude credentials, role grants and provider config.
        # The user's role never broadens ownership, including local administrators.
        with self.db.transaction() as c:
            user = c.execute(
                "SELECT id,username,display_name,locale,email,created_at,disabled "
                "FROM users WHERE id=?",
                (user_id,),
            ).fetchone()
            if not user or user["disabled"]:
                return None
            profile = dict(user)
            del profile["disabled"]
            threads = c.execute(
                "SELECT thread_id,agent_id,title,created_at,last_active,artifacts FROM threads "
                "WHERE user_id=? ORDER BY created_at,thread_id",
                (user_id,),
            ).fetchall()
            agents = c.execute(
                "SELECT agent_id,name,description,created_at,updated_at,is_shared "
                "FROM agents WHERE user_id=? ORDER BY created_at,agent_id",
                (user_id,),
            ).fetchall()
        return {
            "profile": profile,
            "business_records": {
                kind: CustomerRepo(self.db).list_records(kind, user_id)
                for kind in ("customers", "items", "links", "followups")
            },
            "threads": [
                {
                    **dict(row),
                    "artifacts": [a.as_ref() for a in parse_thread_artifacts(row["artifacts"])],
                }
                for row in threads
            ],
            "agents": [dict(row) for row in agents],
        }

    def owns_business_blob(self, user_id: int, item_id: str, blob: str) -> bool:
        item = CustomerRepo(self.db).get("items", user_id, item_id)
        return bool(item and not item.get("deleted_at") and item.get("blob") == blob)

    def private_workspace_owner(self, user_id: int, agent_id: str) -> bool:
        with self.db.connect() as c:
            return (
                c.execute(
                    "SELECT 1 FROM agents a JOIN users u ON u.id=a.user_id "
                    "WHERE a.agent_id=? AND a.user_id=? AND u.disabled=0 AND a.is_shared=0 "
                    "AND NOT EXISTS(SELECT 1 FROM threads t WHERE t.agent_id=a.agent_id AND t.user_id<>?)",
                    (agent_id, user_id, user_id),
                ).fetchone()
                is not None
            )

    def owns_thread(self, user_id: int, thread_id: str, agent_id: str) -> bool:
        with self.db.connect() as c:
            return (
                c.execute(
                    "SELECT 1 FROM threads t JOIN users u ON u.id=t.user_id "
                    "WHERE t.thread_id=? AND t.agent_id=? AND t.user_id=? AND u.disabled=0",
                    (thread_id, agent_id, user_id),
                ).fetchone()
                is not None
            )
