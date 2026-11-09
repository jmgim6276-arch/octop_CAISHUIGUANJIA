#!/usr/bin/env python3
"""lease_calc.py — 租赁现值/摊销引擎（记账凭证-wuwen 计算层数值唯一出口）。

用法：lease_calc.py <command> < input.json > output.json
命令：
  lease-pv        租赁期开始日租赁负债现值（财会〔2018〕35号·第十六/十七/十八条）
                  输出现值、付款额总额、未确认融资费用（=付款额总额−现值）
  lease-amortize  后续摊销表（财会〔2018〕35号·第二十三条固定周期性利率）
                  每期利息/付款冲减/期末余额 + 总利息=未确认融资费用交叉校验 + balanced 收口
  straight-line   直线法折旧/摊销（财会〔2018〕35号·第二十一条参照 4号直线法）
                  使用权资产折旧、短期/低价值简化租金分摊通用

硬闸（与 tax_calc.py 铁律同源）：
  - 折现率禁自填：缺 discount_rate 即报错——取租赁内含利率，无法确定用增量借款利率
  - 折现率必须小数形式（6% 传 0.06），0 < rate < 1，禁百分数整数
  - timing / payments_per_year 必传禁默认；数值结论禁手算替代（含「参考值/验算值」标签）
输入字段与输出 schema 见 cas/cas-21-leases.md 计算硬闸段。
"""
import json
import sys
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")
DOC = "财会〔2018〕35号"


def d(x):
    return Decimal(str(x))


def money(x):
    return d(x).quantize(CENT, rounding=ROUND_HALF_UP)


def err(msg, missing=None):
    return {"ok": False, "error": msg, "missing": missing or []}


def parse_rate(inp):
    """折现率硬闸：必传、数值、小数形式、(0,1) 开区间。"""
    if "discount_rate" not in inp or inp["discount_rate"] is None:
        return None, err("折现率禁自填：必传 discount_rate（取租赁内含利率，无法确定用增量借款利率，来源须写入凭证说明）", ["discount_rate"])
    try:
        rate = d(inp["discount_rate"])
    except Exception:
        return None, err(f"discount_rate 不是数值: {inp['discount_rate']!r}")
    if not (Decimal("0") < rate < Decimal("1")):
        return None, err(f"discount_rate 必须为小数形式且 0<r<1（6% 传 0.06，禁传 6），收到: {inp['discount_rate']!r}")
    return rate, None


def parse_timing_pyp(inp):
    if inp.get("timing") not in ("end", "begin"):
        return None, None, err("timing 必传且 ∈ {\"end\",\"begin\"}（期末付款/期初付款），禁默认")
    pyp = inp.get("payments_per_year")
    if pyp not in (1, 4, 12):
        return None, None, err("payments_per_year 必传且 ∈ {1,4,12}（年付/季付/月付），禁默认")
    return inp["timing"], pyp, None


def parse_payments(inp):
    """payments 明细 / annuity 年金 二选一 → [(period, amount)] 按 period 升序。"""
    has_p, has_a = "payments" in inp and inp["payments"] is not None, "annuity" in inp and inp["annuity"] is not None
    if has_p and has_a:
        return None, err("payments 与 annuity 二选一，禁同传")
    if not has_p and not has_a:
        return None, err("缺付款安排：payments（逐期明细）或 annuity（年金形态）必传其一", ["payments|annuity"])
    rows = []
    if has_p:
        if not isinstance(inp["payments"], list) or not inp["payments"]:
            return None, err("payments 须为非空数组 [{period, amount}]")
        for i, r in enumerate(inp["payments"]):
            try:
                p = int(r["period"])
                a = d(r["amount"])
            except Exception:
                return None, err(f"payments[{i}] 须含整数 period 与数值 amount: {r!r}")
            if p < 1:
                return None, err(f"payments[{i}].period 必须 ≥1，收到 {p}")
            if a <= 0:
                return None, err(f"payments[{i}].amount 必须 >0，收到 {r['amount']!r}")
            rows.append((p, a))
    else:
        try:
            a = d(inp["annuity"]["amount"])
            n = int(inp["annuity"]["periods"])
        except Exception:
            return None, err(f"annuity 须含数值 amount 与整数 periods: {inp.get('annuity')!r}")
        if a <= 0:
            return None, err(f"annuity.amount 必须 >0，收到 {inp['annuity'].get('amount')!r}")
        if n < 1:
            return None, err(f"annuity.periods 必须 ≥1，收到 {n}")
        rows = [(p, a) for p in range(1, n + 1)]
    rows.sort(key=lambda x: x[0])
    periods = [p for p, _ in rows]
    if len(set(periods)) != len(periods):
        return None, err("payments 存在重复 period")
    return rows, None


def gap_warnings(rows):
    """付款期非连续 = 合同可能原貌，也可能漏录——警告不拦截。"""
    periods = {p for p, _ in rows}
    missing = [p for p in range(1, max(periods) + 1) if p not in periods]
    if not missing:
        return []
    shown = ", ".join(str(p) for p in missing[:5]) + ("…" if len(missing) > 5 else "")
    return [f"付款期非连续，缺 period {shown}——确认为合同原貌而非漏录"]


def compute_pv(rows, i, timing):
    one = Decimal(1) + i
    pv = Decimal(0)
    total = Decimal(0)
    for p, a in rows:
        exp = p if timing == "end" else p - 1
        pv += a * (one ** (-exp))
        total += a
    return money(pv), money(total)


# ---------------------------------------------------------------- commands

def cmd_lease_pv(inp):
    rate, e = parse_rate(inp)
    if e:
        return e
    timing, pyp, e = parse_timing_pyp(inp)
    if e:
        return e
    rows, e = parse_payments(inp)
    if e:
        return e
    i = rate / d(pyp)
    pv, total = compute_pv(rows, i, timing)
    return {
        "ok": True,
        "command": "lease-pv",
        "pv": float(pv),                                  # 租赁负债初始计量额（现值）→ 使用权资产成本第一项
        "total_payments": float(total),                   # 尚未支付租赁付款额总额 → 贷 租赁负债——租赁付款额
        "unrecognized_financing_charge": float(total - pv),  # 差额 → 借 租赁负债——未确认融资费用
        "annual_discount_rate": float(rate),
        "periodic_rate": float(i),
        "periods": len(rows),
        "timing": timing,
        "payments_per_year": pyp,
        "warnings": gap_warnings(rows),
        "basis": {"doc_no": DOC, "articles": ["第十六条", "第十七条", "第十八条"]},
    }


def cmd_lease_amortize(inp):
    rate, e = parse_rate(inp)
    if e:
        return e
    timing, pyp, e = parse_timing_pyp(inp)
    if e:
        return e
    rows, e = parse_payments(inp)
    if e:
        return e
    i = rate / d(pyp)
    pv, total = compute_pv(rows, i, timing)
    schedule = []
    opening = pv
    interest_sum = Decimal(0)
    for p, pay in rows:
        pay = money(pay)
        interest = money((opening if timing == "end" else opening - pay) * i)
        principal = pay - interest
        closing = opening - principal
        schedule.append({
            "period": p,
            "opening": float(opening),
            "interest": float(interest),        # 借 财务费用——利息费用（或资本化），贷 租赁负债——未确认融资费用
            "payment": float(pay),              # 借 租赁负债——租赁付款额，贷 银行存款
            "principal": float(principal),
            "closing": float(closing),          # 期末租赁负债摊余成本
        })
        interest_sum += interest
        opening = closing
    residual = opening
    return {
        "ok": True,
        "command": "lease-amortize",
        "pv": float(pv),
        "total_payments": float(total),
        "unrecognized_financing_charge": float(total - pv),
        "periodic_rate": float(i),
        "timing": timing,
        "payments_per_year": pyp,
        "schedule": schedule,
        "totals": {"interest": float(money(interest_sum)), "payments": float(total)},
        "interest_tie_out": float(money(interest_sum) - (total - pv)),  # 总利息 应= 未确认融资费用
        "closing_residual": float(residual),
        "balanced": abs(residual) <= Decimal("0.05"),
        "warnings": gap_warnings(rows),
        "basis": {"doc_no": DOC, "articles": ["第二十三条"]},
    }


def cmd_straight_line(inp):
    missing = [k for k in ("cost", "residual", "life_months") if inp.get(k) is None]
    if missing:
        return err("缺必传字段（禁默认）：" + "、".join(missing), missing)
    try:
        cost, residual = d(inp["cost"]), d(inp["residual"])
        life = int(inp["life_months"])
    except Exception:
        return err("cost/residual 须为数值，life_months 须为整数")
    if cost <= 0:
        return err(f"cost 必须 >0，收到 {inp['cost']!r}")
    if residual < 0 or residual >= cost:
        return err(f"residual 须 0 ≤ residual < cost，收到 {inp['residual']!r}")
    if life < 1:
        return err(f"life_months 必须 ≥1（年为单位自行 ×12 换算），收到 {inp['life_months']!r}")
    depreciable = cost - residual
    per_month = money(depreciable / d(life))
    return {
        "ok": True,
        "command": "straight-line",
        "depreciable_base": float(money(depreciable)),
        "life_months": life,
        "per_month": float(per_month),   # 借 费用科目（按用途），贷 使用权资产累计折旧/累计折旧
        "warnings": [],
        "basis": {"doc_no": DOC, "articles": ["第二十一条（参照4号直线法）"]},
    }


COMMANDS = {
    "lease-pv": cmd_lease_pv,
    "lease-amortize": cmd_lease_amortize,
    "straight-line": cmd_straight_line,
}


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        print(json.dumps({"ok": False, "error": f"用法: lease_calc.py <{'|'.join(COMMANDS)}>"}, ensure_ascii=False))
        return 2
    try:
        inp = json.load(sys.stdin)
    except json.JSONDecodeError as e:
        print(json.dumps({"ok": False, "error": f"输入不是合法 JSON: {e}"}, ensure_ascii=False))
        return 2
    out = COMMANDS[sys.argv[1]](inp)
    out = {k: v for k, v in out.items() if v is not None}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
