#!/usr/bin/env python3
"""lease_calc.py 金标准断言——数值用独立 float 公式重算交叉校验（发版闸，打包排除）。

跑法：python3 scripts/test_lease.py
"""
import json
import subprocess
import sys
from pathlib import Path

ENGINE = str(Path(__file__).parent / "lease_calc.py")
PASS = 0
FAIL = 0


def run(cmd, inp):
    p = subprocess.run([sys.executable, ENGINE, cmd], input=json.dumps(inp),
                       capture_output=True, text=True)
    out = json.loads(p.stdout)
    if not out.get("ok"):
        return p.returncode, out
    return p.returncode, out


def close(a, b, tol=0.005):
    return abs(a - b) <= tol


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {detail}")


def float_pv(payments, rate, pyp, timing):
    """独立重算路径：float 幂，非 Decimal——与引擎不同代码路径交叉验证。"""
    i = rate / pyp
    return sum(a * (1 + i) ** (-(p if timing == "end" else p - 1)) for p, a in payments)


# ── lease-pv ──────────────────────────────────────────────────────────
print("lease-pv:")
rc, o = run("lease-pv", {"annuity": {"amount": 100000, "periods": 5},
                         "timing": "end", "discount_rate": 0.06, "payments_per_year": 1})
check("annuity-end ok", rc == 0 and o.get("ok"))
exp = float_pv([(p, 100000) for p in range(1, 6)], 0.06, 1, "end")
check("annuity-end pv≈独立重算", close(o["pv"], exp, 0.02), f'{o["pv"]} vs {exp:.4f}')
check("annuity-end pv=421236.38", o["pv"] == 421236.38, str(o["pv"]))
check("未确认融资费用=总额-现值", close(o["total_payments"] - o["pv"], o["unrecognized_financing_charge"]))

rc, o = run("lease-pv", {"annuity": {"amount": 100000, "periods": 5},
                         "timing": "begin", "discount_rate": 0.06, "payments_per_year": 1})
exp = float_pv([(p, 100000) for p in range(1, 6)], 0.06, 1, "begin")
check("annuity-begin pv≈独立重算", rc == 0 and close(o["pv"], exp, 0.02), f'{o["pv"]} vs {exp:.4f}')
check("annuity-begin=446510.56", o["pv"] == 446510.56, str(o["pv"]))

uneq = [{"period": 1, "amount": 50000}, {"period": 2, "amount": 80000}]
rc, o = run("lease-pv", {"payments": uneq, "timing": "end", "discount_rate": 0.05, "payments_per_year": 1})
exp = float_pv([(1, 50000), (2, 80000)], 0.05, 1, "end")
check("不等额明细 pv≈独立重算", rc == 0 and close(o["pv"], exp, 0.02), f'{o["pv"]} vs {exp:.4f}')
check("不等额明细 pv=120181.41", o["pv"] == 120181.41, str(o["pv"]))

rc, o = run("lease-pv", {"annuity": {"amount": 10000, "periods": 36},
                         "timing": "end", "discount_rate": 0.045, "payments_per_year": 12})
exp = float_pv([(p, 10000) for p in range(1, 37)], 0.045, 12, "end")
check("月付36期 pv≈独立重算", rc == 0 and close(o["pv"], exp, 0.02), f'{o["pv"]} vs {exp:.4f}')
check("月付 periodic_rate=0.00375", o["periodic_rate"] == 0.00375, str(o["periodic_rate"]))

rc, o = run("lease-pv", {"payments": [{"period": 1, "amount": 100}, {"period": 3, "amount": 100}],
                         "timing": "end", "discount_rate": 0.05, "payments_per_year": 1})
check("缺口警告", rc == 0 and any("period 2" in w for w in o.get("warnings", [])), str(o.get("warnings")))

# ── lease-amortize ────────────────────────────────────────────────────
print("lease-amortize:")
rc, o = run("lease-amortize", {"annuity": {"amount": 100000, "periods": 5},
                               "timing": "end", "discount_rate": 0.06, "payments_per_year": 1})
check("end ok+balanced", rc == 0 and o["balanced"] and abs(o["closing_residual"]) <= 0.05, str(o.get("closing_residual")))
check("end 总利息=未确认融资费用", abs(o["interest_tie_out"]) <= 0.01, str(o["interest_tie_out"]))
r1 = o["schedule"][0]
check("首期利息=421236.38×6%", close(r1["interest"], 25274.18), str(r1["interest"]))
check("末期余额≈0", abs(o["schedule"][-1]["closing"]) <= 0.05, str(o["schedule"][-1]["closing"]))

rc, o = run("lease-amortize", {"annuity": {"amount": 100000, "periods": 5},
                               "timing": "begin", "discount_rate": 0.06, "payments_per_year": 1})
check("begin ok+balanced", rc == 0 and o["balanced"], str(o.get("closing_residual")))
check("begin 首期利息=(pv-付款)×i", close(o["schedule"][0]["interest"], (446510.56 - 100000) * 0.06, 0.05),
      str(o["schedule"][0]["interest"]))

rc, o = run("lease-amortize", {"payments": uneq, "timing": "end", "discount_rate": 0.05, "payments_per_year": 1})
check("不等额 ok+balanced", rc == 0 and o["balanced"] and len(o["schedule"]) == 2, str(o.get("closing_residual")))
check("不等额 总利息=130000-120181.41", abs(o["totals"]["interest"] - (130000 - 120181.41)) <= 0.02, str(o["totals"]))

rc, o = run("lease-amortize", {"annuity": {"amount": 10000, "periods": 36},
                               "timing": "end", "discount_rate": 0.045, "payments_per_year": 12})
check("月付36期 ok+balanced", rc == 0 and o["balanced"], str(o.get("closing_residual")))

# ── straight-line ─────────────────────────────────────────────────────
print("straight-line:")
rc, o = run("straight-line", {"cost": 421236.38, "residual": 0, "life_months": 60})
check("月折旧=7020.61", rc == 0 and o["per_month"] == 7020.61, str(o.get("per_month")))
rc, o = run("straight-line", {"cost": 100000, "residual": 5000, "life_months": 120})
check("残值口径", rc == 0 and o["per_month"] == 791.67 and o["depreciable_base"] == 95000.00, str(o))

# ── 硬闸（禁默认/禁自填/禁手算逃逸口） ─────────────────────────────────
print("硬闸:")
base = {"annuity": {"amount": 100000, "periods": 5}, "timing": "end", "payments_per_year": 1, "discount_rate": 0.06}
rc, o = run("lease-pv", {k: v for k, v in base.items() if k != "timing"})
check("缺 timing 拒绝", rc != 0 and not o["ok"] and "timing" in o["error"])
rc, o = run("lease-pv", {k: v for k, v in base.items() if k != "payments_per_year"})
check("缺 payments_per_year 拒绝", rc != 0 and "payments_per_year" in o["error"])
rc, o = run("lease-pv", {k: v for k, v in base.items() if k != "discount_rate"})
check("缺 discount_rate 拒绝+禁自填文案", rc != 0 and "禁自填" in o["error"])
rc, o = run("lease-pv", {**base, "discount_rate": 6})
check("百分数整数拒绝", rc != 0 and "小数形式" in o["error"])
rc, o = run("lease-pv", {**base, "discount_rate": 0})
check("零折现率拒绝", rc != 0)
rc, o = run("lease-pv", {"annuity": {"amount": 100000, "periods": 5},
                         "payments": uneq, "timing": "end", "discount_rate": 0.06, "payments_per_year": 1})
check("payments+annuity 同传拒绝", rc != 0 and "二选一" in o["error"])
rc, o = run("lease-pv", {**base, "discount_rate": 0.06, "payments_per_year": 6})
check("非法 payments_per_year 拒绝", rc != 0)
rc, o = run("lease-pv", {"payments": [{"period": 0, "amount": 100}], "timing": "end",
                         "discount_rate": 0.06, "payments_per_year": 1})
check("period<1 拒绝", rc != 0)
rc, o = run("straight-line", {"cost": 100000, "residual": 0, "life_months": 0})
check("life_months<1 拒绝", rc != 0)
rc, o = run("straight-line", {"cost": 100000, "residual": 100000, "life_months": 60})
check("residual≥cost 拒绝", rc != 0)

print(f"\n{PASS}/{PASS + FAIL} PASS")
sys.exit(1 if FAIL else 0)
