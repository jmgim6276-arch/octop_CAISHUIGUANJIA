"""Scheduled single pass for one private ledger. No external calls by default."""

from pathlib import Path
import argparse
import runpy
from datetime import datetime
from openpyxl import load_workbook
import json
from hashlib import sha256


def scan(ledger, folder, budget, policy, authorized):
    folder.mkdir(parents=True, exist_ok=True)
    state = folder / "index.json"
    previous = json.loads(state.read_bytes()) if state.exists() else {}
    owner = sha256(str(ledger.resolve()).encode()).hexdigest()
    if previous and previous["ledger"] != owner:
        raise ValueError("每个台账使用独立输出目录")
    target = folder / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".xlsx")
    radar = Path(__file__).with_name("radar.py")
    runpy.run_path(str(radar))["run"](ledger, target, budget, authorized, policy=policy)
    report = load_workbook(target)
    old = previous.get("entries", {})
    entries = {}
    for row in list(report["商机池"].values)[1:]:
        if row[2] > 0:
            entries[row[0]] = json.dumps(row[1:11], ensure_ascii=False)
    for row in list(report["提醒"].values)[1:]:
        entries[row[0]] = entries.get(row[0], "") + str(row[2])
    delta = report.create_sheet("本次变化", 0)
    delta.append(["商机编号", "变化", "企业", "触发原因", "下一步"])
    for row in list(report["商机池"].values)[1:]:
        key = row[0]
        if key in entries and old.get(key) != entries[key]:
            delta.append([key, "更新" if key in old else "新增", row[1], row[4], row[6]])
            for cell in delta[delta.max_row]:
                if cell.data_type == "f":
                    cell.data_type = "s"
    for col in "ABCDE":
        delta.column_dimensions[col].width = 36
    delta.freeze_panes = "A2"
    report.save(target)
    temp = target.with_suffix(".tmp")
    temp.write_text(
        json.dumps(dict(ledger=owner, entries=entries), ensure_ascii=False), encoding="utf8"
    )
    temp.replace(state)
    print(target.name, delta.max_row - 1)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("ledger", type=Path)
    p.add_argument("folder", type=Path)
    p.add_argument("--online", type=int, choices=range(101), default=0)
    p.add_argument("--authorized", action="store_true")
    p.add_argument("--policy", action="store_true")
    args = p.parse_args()
    scan(args.ledger, args.folder, args.online, args.policy, args.authorized)
