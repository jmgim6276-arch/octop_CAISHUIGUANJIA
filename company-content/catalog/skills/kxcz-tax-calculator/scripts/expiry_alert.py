#!/usr/bin/env python3
"""rates.json 有效期到期预警扫描——按"优惠到期成批"触发表。

用法：
  python3 expiry_alert.py [--within-days N]
    --within-days N: 在 N 天内到期的规则全列出（默认 60 = 提前两个月预警）
无参数：从 now 起 60 天内到期的全部规则 + 临界警告（距到期 <30 天）。

输出：按到期日排序的清单，含 path/doc_no/article/valid_until/days_left。
锚基准日：来自 rates.json 顶层 verified_at；预警以今天日期计（要求 python3.12+ 用 datetime.now()）。
"""
import argparse
import json
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).parent
RATES = json.loads((HERE / "rates.json").read_text(encoding="utf-8"))
TODAY = date.today()


def walk(node, path=()):
    """遍历 rates.json，yield (path, leaf_dict) where leaf_dict 是含 doc_no/article/valid_until 的规则节点。"""
    if isinstance(node, dict):
        if "doc_no" in node and "valid_until" in node and node["valid_until"] != "permanent":
            yield path, node
        else:
            for k, v in node.items():
                yield from walk(v, path + (k,))


def parse_date(s):
    if s is None or s == "permanent":
        return None
    return datetime.strptime(s, "%Y-%m-%d").date()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--within-days", type=int, default=60)
    ns = ap.parse_args()

    horizon = ns.within_days
    rows = []
    for path, leaf in walk(RATES):
        vu = parse_date(leaf.get("valid_until"))
        if not vu:
            continue
        days_left = (vu - TODAY).days
        if days_left > horizon:
            continue
        rows.append({"path": ".".join(path), "doc_no": leaf["doc_no"],
                     "article": leaf.get("article", ""), "valid_until": str(vu),
                     "days_left": days_left, "verified_at": RATES.get("verified_at", "")})

    rows.sort(key=lambda r: r["days_left"])
    print(json.dumps({"today": str(TODAY), "horizon_days": horizon,
                      "rules_within_horizon": len(rows), "rules": rows},
                     ensure_ascii=False, indent=2))
    if rows and rows[0]["days_left"] < 30:
        print(f"\n⚠ 临界警告：{rows[0]['doc_no']} 距到期 {rows[0]['days_left']} 天，立即核查续期文件", file=__import__("sys").stderr)


if __name__ == "__main__":
    main()