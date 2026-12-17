"""Scheduled single pass for one private ledger. No external calls by default."""

import argparse
import json
import runpy
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path

from openpyxl import load_workbook


def digest(value):
    return sha256(value.encode("utf8")).hexdigest()


def changes(report, previous, today):
    # A skipped or interrupted scan is not evidence that an item was resolved.
    entries = previous.get("entries", {}).copy()
    if "version" not in previous:
        # Older indexes stored the actual customer IDs and report rows.
        entries = {digest("商机池|" + key): "v1:" + digest(value) for key, value in entries.items()}
    alerts = {}
    for key, _, status in report["提醒"].iter_rows(min_row=2, max_col=3, values_only=True):
        alerts[key] = alerts.get(key, "") + str(status)
    delta = report.create_sheet("本次变化", 0)
    delta.append(["事项编号", "变化", "企业", "触发原因", "下一步", "分流"])
    for lane in ("商机池", "专业复核", "履约"):
        if lane not in report:
            continue
        for line, row in enumerate(report[lane].iter_rows(min_row=2, values_only=True), 2):
            if not row[0]:
                continue
            key = digest(lane + "|" + row[0])
            old = entries.get(key)
            if lane == "商机池":
                if row[2] <= 0:
                    if row[3] != "待补资料":
                        entries.pop(key, None)
                    continue
                reminder = alerts.get(row[0], "")
                entries[key] = digest(json.dumps(row[1:], ensure_ascii=False) + reminder)
                if old and old.startswith("v1:"):
                    legacy = list(row[1:11])
                    # The original report left an unassigned owner blank.
                    if legacy[7] == "待分配":
                        legacy[7] = None
                    if old == "v1:" + digest(json.dumps(legacy, ensure_ascii=False) + reminder):
                        continue
                ident, client, reason, action = row[0], row[1], row[4], row[6]
            else:
                due = row[4]
                overdue = bool(due) and date.fromisoformat(str(due)[:10]) <= today
                entries[key] = digest(json.dumps([row, overdue], ensure_ascii=False, default=str))
                action = ("到期，" if overdue else "") + f"查看{lane}第{line}行"
                if lane == "专业复核":
                    # Do not copy risk evidence or identifiers into the change summary.
                    ident, client, reason = key[:12], None, "需专业人员查看"
                else:
                    ident, client, reason = row[:3]
            if old == entries[key]:
                continue
            delta.append([ident, "更新" if old else "新增", client, reason, action, lane])
            for cell in delta[delta.max_row]:
                if cell.data_type == "f":
                    cell.data_type = "s"
    for col in "ABCDEF":
        delta.column_dimensions[col].width = 36
    delta.freeze_panes = "A2"
    delta.auto_filter.ref = delta.dimensions
    return entries, delta.max_row - 1


def scan(ledger, folder, budget, policy, authorized):
    folder.mkdir(parents=True, exist_ok=True)
    state = folder / "index.json"
    previous = json.loads(state.read_bytes()) if state.exists() else {}
    owner = digest(str(ledger.resolve()))
    if previous and previous["ledger"] != owner:
        raise ValueError("每个台账使用独立输出目录")
    target = folder / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".xlsx")
    radar = Path(__file__).with_name("radar.py")
    runpy.run_path(str(radar))["run"](ledger, target, budget, authorized, policy=policy)
    report = load_workbook(target)
    try:
        entries, count = changes(report, previous, date.today())
        report.save(target)
    finally:
        report.close()
    temp = target.with_suffix(".tmp")
    temp.write_text(
        json.dumps({"version": 2, "ledger": owner, "entries": entries}), encoding="utf8"
    )
    temp.replace(state)
    print(target.name, count)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("ledger", type=Path)
    p.add_argument("folder", type=Path)
    p.add_argument("--online", type=int, choices=range(101), default=0)
    p.add_argument("--authorized", action="store_true")
    p.add_argument("--policy", action="store_true")
    args = p.parse_args()
    scan(args.ledger, args.folder, args.online, args.policy, args.authorized)
