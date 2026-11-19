"""Append key assignment snapshots within the caller's allocation transaction."""

from __future__ import annotations

from typing import Any

from octop.infra.utils.ulid import new_ulid


def record_key_binding(c: Any, key_id: str, account_id: str, now: int) -> None:
    c.execute(
        "INSERT INTO company_key_bindings(binding_id,key_id,account_id,customer_name,"
        "owner_username,bound_at,usage_baseline) "
        "SELECT ?,k.key_id,a.account_id,a.name,u.username,?,k.next_usage_baseline "
        "FROM company_model_keys k JOIN company_accounts a ON a.account_id=k.account_id "
        "LEFT JOIN company_members m ON m.account_id=a.account_id AND m.kind='owner' "
        "LEFT JOIN users u ON u.id=m.user_id WHERE k.key_id=? AND a.account_id=?",
        (new_ulid(), now, key_id, account_id),
    )
