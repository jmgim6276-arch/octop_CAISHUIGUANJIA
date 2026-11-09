"""投资评价：仅按已给现金流计算；输入失败不替换成示例项目。"""

import argparse
import json
import math
import sys
from pathlib import Path


def validate(cash_flows, rate):
    if not isinstance(cash_flows, list) or len(cash_flows) < 2:
        raise ValueError("cash_flows 须包含时点0和至少一期期末现金流")
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in cash_flows):
        raise ValueError("现金流须为有限数值")
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not math.isfinite(rate) or rate <= -1:
        raise ValueError("wacc 须为大于-1的有限小数")


def calculate_npv(cash_flows, rate):
    validate(cash_flows, rate)
    return sum(cf / (1 + rate) ** t for t, cf in enumerate(cash_flows))


def calculate_irr(cash_flows, max_iter=1000, tol=1e-8):
    validate(cash_flows, 0)
    signs = [1 if cf > 0 else -1 for cf in cash_flows if cf]
    if sum(a != b for a, b in zip(signs, signs[1:])) != 1:
        return None
    low, high = -0.999, 1.0
    while calculate_npv(cash_flows, low) * calculate_npv(cash_flows, high) > 0 and high < 1e6:
        high *= 2
    if calculate_npv(cash_flows, low) * calculate_npv(cash_flows, high) > 0:
        return None
    for _ in range(max_iter):
        mid = (low + high) / 2
        value = calculate_npv(cash_flows, mid)
        if abs(value) < tol or high - low < 1e-12:
            return mid
        if value * calculate_npv(cash_flows, low) <= 0:
            high = mid
        else:
            low = mid
    return None


def calculate_payback(cash_flows):
    cumulative = 0
    for i, cf in enumerate(cash_flows):
        cumulative += cf
        if cumulative >= 0:
            return 0 if i == 0 else i - 1 + abs(cumulative - cf) / cf
    return None


def calculate_dynamic_payback(cash_flows, rate):
    return calculate_payback([cf / (1 + rate) ** t for t, cf in enumerate(cash_flows)])


def evaluate_investment(project_data):
    cash_flows, rate = project_data["cash_flows"], project_data["wacc"]
    validate(cash_flows, rate)
    if cash_flows[0] >= 0:
        raise ValueError("投资评价要求时点0为负的初始投入")
    nopat = project_data.get("terminal_year_nopat")
    capital = project_data.get("invested_capital")
    for name, value in [("terminal_year_nopat", nopat), ("invested_capital", capital)]:
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
            raise ValueError(name + " 须为有限数值或留空")
    if capital is not None and capital <= 0:
        raise ValueError("invested_capital 须大于0")
    metrics = {
        "npv": calculate_npv(cash_flows, rate), "irr": calculate_irr(cash_flows), "wacc": rate,
        "payback_years": calculate_payback(cash_flows),
        "dynamic_payback_years": calculate_dynamic_payback(cash_flows, rate),
        "roic": nopat / capital if nopat is not None and capital is not None else None,
        "eva": nopat - capital * rate if nopat is not None and capital is not None else None,
    }
    return {"name": project_data.get("name"), "metrics": metrics,
            "rate_unit": "decimal", "recommendation": "限定假设测算；真实投资决策待核实",
            "limitations": ["ROIC/EVA仅在明确提供投入资本和NOPAT时计算", "非常规现金流或无法可靠求根时IRR留空"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="项目JSON；不自动运行示例数据")
    parser.add_argument("--result-json", type=Path)
    args = parser.parse_args()
    try:
        result = evaluate_investment(json.loads(args.input.read_text("utf-8")))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("输入失败：" + str(exc), file=sys.stderr)
        return 1
    if args.result_json:
        args.result_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    # Console code pages differ across Windows installations and CI hosts.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
