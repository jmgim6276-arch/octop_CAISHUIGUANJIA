"""Reconcile archive file ownership after an explicit system-restore owner remap."""

from __future__ import annotations

import hashlib
import shutil

from octop.infra.customers.service import payload
from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos.customers import CustomerRepo
from octop.infra.utils.paths import PathLayout


def reconcile_archive_owners(paths: PathLayout, pool: DatabasePool) -> None:
    repo = CustomerRepo(pool)
    root = paths.customers_dir.resolve()
    for uid in repo.owners():
        for item in repo.list_records("items", uid) + repo.list_records("items", uid, trash=True):
            rel = str(item.get("blob") or "")
            if not rel:
                continue
            source = (root / rel).resolve()
            if not source.is_relative_to(root) or not source.is_file():
                raise ValueError("customer archive backup content missing")
            if hashlib.sha256(source.read_bytes()).hexdigest() != item.get("sha256"):
                raise ValueError("customer archive backup digest mismatch")
            new_rel = f"{uid}/{source.name}"
            target = root / new_rel
            if target != source:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                repo.update("items", uid, item["id"], {**payload(item), "blob": new_rel})
