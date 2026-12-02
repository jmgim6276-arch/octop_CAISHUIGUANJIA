"""
财务指标计算器
输入：字典格式的财务数据
输出：计算后的各类财务指标及风险评级
"""

def calc_indicators(data: dict) -> dict:
    """
    data 字段说明（所有金额单位：万元，可为 None 表示未提供）：
    资产负债表：
      total_assets, total_liabilities, equity,
      current_assets, current_liabilities,
      cash, accounts_receivable, inventory, fixed_assets
      (上期对应加 _prev 后缀，如 total_assets_prev)
    利润表：
      revenue, cogs, gross_profit, selling_exp, admin_exp, finance_exp, net_profit
      (上期对应加 _prev 后缀)
    现金流量表：
      cfo, cfi, cff, cash_end, cash_inflow_from_ops
    """
    results = {}
    warnings = []

    def safe_div(a, b, default=None):
        if a is None or b is None or b == 0:
            return default
        return round(a / b, 4)

    def pct_change(curr, prev):
        if curr is None or prev is None or prev == 0:
            return None
        return round((curr - prev) / abs(prev), 4)

    def pct(value, label=""):
        if value is None:
            return "—"
        return f"{value*100:.2f}%"

    def fmt(value, unit="万元"):
        if value is None:
            return "—"
        return f"{value:,.2f}{unit}"

    # ── 盈利能力 ──
    revenue = data.get("revenue")
    cogs = data.get("cogs")
    gross_profit = data.get("gross_profit") or ((revenue - cogs) if revenue and cogs else None)
    net_profit = data.get("net_profit")
    equity = data.get("equity")
    equity_prev = data.get("equity_prev")
    revenue_prev = data.get("revenue_prev")

    gross_margin = safe_div(gross_profit, revenue)
    net_margin = safe_div(net_profit, revenue)
    revenue_growth = pct_change(revenue, revenue_prev)
    avg_equity = ((equity or 0) + (equity_prev or 0)) / 2 if equity or equity_prev else None
    roe = safe_div(net_profit, avg_equity)

    results["盈利能力"] = {
        "营业收入": fmt(revenue),
        "营业收入增长率": pct(revenue_growth),
        "毛利润": fmt(gross_profit),
        "毛利率": pct(gross_margin),
        "净利润": fmt(net_profit),
        "净利率": pct(net_margin),
        "ROE（净资产收益率）": pct(roe),
        "_raw": {
            "gross_margin": gross_margin,
            "net_margin": net_margin,
            "revenue_growth": revenue_growth,
            "roe": roe,
            "net_profit": net_profit,
        }
    }

    # ── 偿债能力 ──
    current_assets = data.get("current_assets")
    current_liabilities = data.get("current_liabilities")
    inventory = data.get("inventory")
    total_assets = data.get("total_assets")
    total_liabilities = data.get("total_liabilities")

    current_ratio = safe_div(current_assets, current_liabilities)
    quick_assets = (current_assets - (inventory or 0)) if current_assets else None
    quick_ratio = safe_div(quick_assets, current_liabilities)
    debt_ratio = safe_div(total_liabilities, total_assets)

    results["偿债能力"] = {
        "流动比率": f"{current_ratio:.2f}" if current_ratio else "—",
        "速动比率": f"{quick_ratio:.2f}" if quick_ratio else "—",
        "资产负债率": pct(debt_ratio),
        "_raw": {
            "current_ratio": current_ratio,
            "quick_ratio": quick_ratio,
            "debt_ratio": debt_ratio,
        }
    }

    # ── 营运能力 ──
    accounts_receivable = data.get("accounts_receivable")
    ar_prev = data.get("accounts_receivable_prev")
    inventory_prev = data.get("inventory_prev")

    avg_ar = ((accounts_receivable or 0) + (ar_prev or 0)) / 2 if accounts_receivable else None
    avg_inv = ((inventory or 0) + (inventory_prev or 0)) / 2 if inventory else None

    ar_turnover_days = safe_div(365, safe_div(revenue, avg_ar)) if revenue and avg_ar else None
    inv_turnover_days = safe_div(365, safe_div(cogs, avg_inv)) if cogs and avg_inv else None

    results["营运能力"] = {
        "应收账款周转天数": f"{ar_turnover_days:.1f}天" if ar_turnover_days else "—",
        "存货周转天数": f"{inv_turnover_days:.1f}天" if inv_turnover_days else "—",
        "_raw": {
            "ar_turnover_days": ar_turnover_days,
            "inv_turnover_days": inv_turnover_days,
        }
    }

    # ── 现金流质量 ──
    cfo = data.get("cfo")
    cfi = data.get("cfi")
    cff = data.get("cff")
    cash_inflow = data.get("cash_inflow_from_ops")

    cash_to_revenue = safe_div(cash_inflow, revenue)
    cash_to_profit = safe_div(cfo, net_profit)

    results["现金流质量"] = {
        "经营活动现金流净额": fmt(cfo),
        "收现比": pct(cash_to_revenue) if cash_to_revenue else "—",
        "净利现金含量": f"{cash_to_profit:.2f}" if cash_to_profit else "—",
        "_raw": {
            "cfo": cfo,
            "cfi": cfi,
            "cff": cff,
            "cash_to_profit": cash_to_profit,
            "cash_to_revenue": cash_to_revenue,
        }
    }

    # ── 风险信号 ──
    raw = {
        "net_profit": net_profit,
        "current_ratio": current_ratio,
        "debt_ratio": debt_ratio,
        "ar_turnover_days": ar_turnover_days,
        "cfo": cfo,
        "revenue_growth": revenue_growth,
        "inv_turnover_days": inv_turnover_days,
    }

    selling = data.get("selling_exp") or 0
    admin = data.get("admin_exp") or 0
    finance_exp = data.get("finance_exp") or 0
    period_exp_ratio = safe_div(selling + admin + finance_exp, revenue)

    risk_signals = []

    if net_profit is not None and net_profit < 0:
        risk_signals.append({"level": "🔴", "item": "亏损风险", "detail": f"净利润为 {fmt(net_profit)}，企业处于亏损状态，需立即关注成本与收入结构。"})
    if current_ratio is not None and current_ratio < 1:
        risk_signals.append({"level": "🔴", "item": "短期偿债压力严峻", "detail": f"流动比率仅 {current_ratio:.2f}，短期偿债能力不足，存在资金链断裂风险。"})
    if debt_ratio is not None and debt_ratio > 0.7:
        risk_signals.append({"level": "🟡", "item": "负债比率偏高", "detail": f"资产负债率 {pct(debt_ratio)}，超出70%警戒线，财务杠杆风险较大。"})
    if ar_turnover_days is not None and ar_turnover_days > 90:
        risk_signals.append({"level": "🟡", "item": "应收账款回款慢", "detail": f"应收账款平均回款周期 {ar_turnover_days:.0f} 天，超过90天，存在坏账风险。"})
    if cfo is not None and cfo < 0:
        risk_signals.append({"level": "🟡", "item": "经营现金流为负", "detail": f"经营活动现金流净额 {fmt(cfo)}，主营业务造血能力不足。"})
    if revenue_growth is not None and revenue_growth < -0.1:
        risk_signals.append({"level": "🟡", "item": "收入下滑", "detail": f"营业收入同比下降 {pct(revenue_growth)}，市场拓展或产品竞争力需重点关注。"})
    if period_exp_ratio is not None and period_exp_ratio > 0.3:
        risk_signals.append({"level": "🟡", "item": "期间费用率偏高", "detail": f"期间费用率 {pct(period_exp_ratio)}，超过30%，费用管控存在优化空间。"})
    if inv_turnover_days is not None and inv_turnover_days > 180:
        risk_signals.append({"level": "🟡", "item": "存货积压", "detail": f"存货周转天数 {inv_turnover_days:.0f} 天，超过180天，库存占用资金较多。"})

    results["风险信号"] = risk_signals if risk_signals else [{"level": "🟢", "item": "未发现明显风险", "detail": "基于当前数据，各核心指标处于健康区间。"}]

    return results


if __name__ == "__main__":
    # 示例测试数据
    sample_data = {
        "revenue": 5000, "revenue_prev": 4200,
        "cogs": 3200, "gross_profit": 1800,
        "selling_exp": 300, "admin_exp": 400, "finance_exp": 80,
        "net_profit": 420, "net_profit_prev": 380,
        "total_assets": 8000, "total_assets_prev": 7200,
        "total_liabilities": 4200, "equity": 3800, "equity_prev": 3400,
        "current_assets": 3500, "current_liabilities": 2800,
        "cash": 800, "accounts_receivable": 1200, "accounts_receivable_prev": 1000,
        "inventory": 600, "inventory_prev": 550,
        "cfo": 580, "cfi": -300, "cff": 100,
        "cash_inflow_from_ops": 4800,
    }

    import json
    result = calc_indicators(sample_data)
    print(json.dumps(result, ensure_ascii=False, indent=2))
