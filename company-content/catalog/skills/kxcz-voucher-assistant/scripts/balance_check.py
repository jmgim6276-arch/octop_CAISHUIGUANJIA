#!/usr/bin/env python3
"""借贷平衡校验——铁律 6：不平衡禁出凭证。

用法：echo '<entries_json>' | balance_check.py
输入：{"entries": [{"voucher_no": "记-001", "lines": [{"debit": 113000, "credit": 0,
        "account": "银行存款"}, {"debit": 0, "credit": 100000, "account": "主营业务收入"},
        {"debit": 0, "credit": 13000, "account": "应交税费——应交增值税(销项税额)"}]}]}
校验：①每张凭证借方合计=贷方合计 ②每行只有一个方向（debit/credit 二选一，>0）
      ③金额>0 ④科目非空。输出 JSON。
自测：balance_check.py --self-test
"""
import json
import sys
from decimal import Decimal, ROUND_HALF_UP


def d(x):
    return Decimal(str(x))


def money(x):
    return d(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def check(data):
    problems = []
    if not isinstance(data, dict) or "entries" not in data or not data["entries"]:
        return {"ok": False, "error": "缺少 entries 或为空", "problems": ["missing entries"]}
    for i, voucher in enumerate(data["entries"]):
        vid = voucher.get("voucher_no", f"#{i+1}")
        lines = voucher.get("lines") or []
        if not lines:
            problems.append(f"{vid}: 无分录行")
            continue
        total_d, total_c = Decimal("0"), Decimal("0")
        for j, line in enumerate(lines):
            debit = d(line.get("debit", 0))
            credit = d(line.get("credit", 0))
            account = (line.get("account") or "").strip()
            if not account:
                problems.append(f"{vid} 行{j+1}: 科目为空")
            if debit > 0 and credit > 0:
                problems.append(f"{vid} 行{j+1} [{account}]: 借贷方向同时有值")
            if debit == 0 and credit == 0:
                problems.append(f"{vid} 行{j+1} [{account}]: 金额为零")
            if debit < 0 or credit < 0:
                problems.append(f"{vid} 行{j+1} [{account}]: 金额为负")
            total_d += debit
            total_c += credit
        if total_d != total_c:
            diff = money(total_d - total_c)
            problems.append(f"{vid}: 借方合计 {money(total_d)} ≠ 贷方合计 {money(total_c)}（差 {diff}）")
    return {"ok": not problems, "problems": problems,
            "summary": {"vouchers": len(data["entries"]),
                        "total_debit": float(money(sum(d(l.get("debit", 0)) for v in data["entries"] for l in (v.get("lines") or [])))),
                        "total_credit": float(money(sum(d(l.get("credit", 0)) for v in data["entries"] for l in (v.get("lines") or []))))}}


def self_test():
    good = {"entries": [{"voucher_no": "记-001", "lines": [
        {"debit": 113000, "credit": 0, "account": "银行存款"},
        {"debit": 0, "credit": 100000, "account": "主营业务收入"},
        {"debit": 0, "credit": 13000, "account": "应交税费——应交增值税(销项税额)"}]}]}
    bad = {"entries": [{"voucher_no": "记-002", "lines": [
        {"debit": 1000, "credit": 0, "account": "管理费用"},
        {"debit": 0, "credit": 900, "account": "库存现金"}]},
        {"voucher_no": "记-003", "lines": [
        {"debit": 500, "credit": 500, "account": "坏行"},
        {"debit": 0, "credit": 0, "account": ""}]}]}
    r1, r2 = check(good), check(bad)
    assert r1["ok"] and not r1["problems"], r1
    assert not r2["ok"] and len(r2["problems"]) == 4, r2
    print("self-test: 2/2 PASS")
    return 0


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--self-test":
        return self_test()
    try:
        data = json.load(sys.stdin)
    except json.JSONDecodeError as e:
        print(json.dumps({"ok": False, "error": f"输入不是合法 JSON: {e}"}, ensure_ascii=False))
        return 2
    out = check(data)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
