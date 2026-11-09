#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tax-risk-check / scripts/risk_score.py
企业税务风险评分计算工具

用法：
    python risk_score.py                    # 交互式输入
    python risk_score.py --json input.json  # 从 JSON 文件读取风险数据
    python risk_score.py --output report    # 输出评分报告

输出：
    - 各模块风险评分（0-100）
    - 综合风险等级（高/中/低）
    - 优先整改建议列表
"""

import json
import sys
import argparse
from dataclasses import dataclass, field
from typing import List, Dict, Optional


# ─────────────────────────────────────────────
# 风险项定义
# ─────────────────────────────────────────────

@dataclass
class RiskItem:
    """单个风险项"""
    module: str          # 模块：vat / cit / invoice / iit / incentive
    code: str            # 风险代码，如 VAT-01
    description: str     # 风险描述
    severity: int        # 严重程度：3=高/2=中/1=低
    confirmed: bool = False  # 是否已确认存在
    amount: float = 0.0      # 涉及金额（元），0 表示未知
    note: str = ""           # 备注


# ─────────────────────────────────────────────
# 内置风险项库（可扩展）
# ─────────────────────────────────────────────

RISK_LIBRARY: List[RiskItem] = [
    # 增值税
    RiskItem("vat", "VAT-01", "收入隐匿或少申报增值税", 3),
    RiskItem("vat", "VAT-02", "取得虚假或异常增值税专用发票", 3),
    RiskItem("vat", "VAT-03", "不得抵扣进项税额已抵扣", 2),
    RiskItem("vat", "VAT-04", "视同销售未申报", 2),
    RiskItem("vat", "VAT-05", "混合销售税率适用错误", 2),
    RiskItem("vat", "VAT-06", "留抵税额长期大额异常", 1),
    RiskItem("vat", "VAT-07", "纳税义务时间（收入确认时点）错误", 1),

    # 企业所得税
    RiskItem("cit", "CIT-01", "收入提前或延迟确认", 2),
    RiskItem("cit", "CIT-02", "税前扣除凭证不合规（大额）", 3),
    RiskItem("cit", "CIT-03", "业务招待费超标准扣除", 2),
    RiskItem("cit", "CIT-04", "广告费/业务宣传费超标准扣除", 2),
    RiskItem("cit", "CIT-05", "关联交易定价不符合独立交易原则", 3),
    RiskItem("cit", "CIT-06", "虚列工资薪金", 3),
    RiskItem("cit", "CIT-07", "利息支出超标准扣除", 2),
    RiskItem("cit", "CIT-08", "亏损弥补年限超期", 2),
    RiskItem("cit", "CIT-09", "不征税收入处理不当", 2),

    # 发票管理
    RiskItem("invoice", "INV-01", "开具发票与实际业务不符（虚开嫌疑）", 3),
    RiskItem("invoice", "INV-02", "取得异常发票未及时处理", 3),
    RiskItem("invoice", "INV-03", "红字发票开具不规范", 2),
    RiskItem("invoice", "INV-04", "发票抬头/税号填写错误", 1),
    RiskItem("invoice", "INV-05", "跨期发票处理不合规", 1),

    # 个人所得税
    RiskItem("iit", "IIT-01", "工资薪金未全员申报", 3),
    RiskItem("iit", "IIT-02", "劳务报酬未代扣代缴", 2),
    RiskItem("iit", "IIT-03", "员工福利实物未并入工资申报", 2),
    RiskItem("iit", "IIT-04", "高管高收入人员税负明显偏低", 2),
    RiskItem("iit", "IIT-05", "股权激励个税处理不当", 2),

    # 税收优惠
    RiskItem("incentive", "INC-01", "高新技术企业资质不持续满足", 3),
    RiskItem("incentive", "INC-02", "研发加计扣除辅助账不完整", 2),
    RiskItem("incentive", "INC-03", "小微企业优惠条件不持续满足", 2),
    RiskItem("incentive", "INC-04", "地方税收优惠无书面依据", 2),
]

MODULE_NAMES = {
    "vat": "增值税",
    "cit": "企业所得税",
    "invoice": "发票管理",
    "iit": "个人所得税",
    "incentive": "税收优惠",
}

SEVERITY_LABELS = {3: "🔴 高风险", 2: "🟡 中风险", 1: "🟢 低风险"}
SEVERITY_SCORES = {3: 40, 2: 20, 1: 5}  # 每个风险项的基础分值


# ─────────────────────────────────────────────
# 评分计算
# ─────────────────────────────────────────────

def calculate_module_score(module: str, confirmed_items: List[RiskItem], assessed=False) -> Dict:
    """计算单模块风险评分（0=无风险，100=最高风险）"""
    module_items = [r for r in confirmed_items if r.module == module]
    if not module_items:
        return {"score": 0 if assessed else None,
                "level": "无已确认风险项（已完成核查）" if assessed else "资料不足，未完成核查",
                "assessed": assessed, "items": []}

    raw_score = sum(SEVERITY_SCORES[item.severity] for item in module_items)
    # 归一化到 0-100，上限封顶
    score = min(100, raw_score)

    if score >= 60:
        level = "🔴 高风险"
    elif score >= 30:
        level = "🟡 中风险"
    else:
        level = "🟢 低风险"

    return {
        "score": score,
        "assessed": assessed,
        "level": level,
        "items": [{"code": i.code, "description": i.description,
                   "severity": SEVERITY_LABELS[i.severity], "amount": i.amount} for i in module_items],
    }


def calculate_overall_score(module_results: Dict) -> Dict:
    """计算综合评分，高风险模块权重更大"""
    weights = {"vat": 0.25, "cit": 0.25, "invoice": 0.20, "iit": 0.15, "incentive": 0.15}
    missing = [m for m in weights if not module_results.get(m, {}).get("assessed")]
    if missing:
        return {"score": None, "level": "资料不足，暂不能形成综合评级", "missing_modules": missing}
    weighted_score = sum(
        module_results.get(m, {}).get("score", 0) * w for m, w in weights.items()
    )
    overall = min(100, round(weighted_score))

    if overall >= 60:
        level = "🔴 高风险"
    elif overall >= 30:
        level = "🟡 中风险"
    else:
        level = "🟢 低风险"

    return {"score": overall, "level": level}


# ─────────────────────────────────────────────
# 输出报告
# ─────────────────────────────────────────────

def print_report(confirmed_items: List[RiskItem], company_name: str = "待填写", assessed_modules=()):
    """打印风险评分报告"""
    print("\n" + "=" * 60)
    print(f"  企业税务风险自查评分报告")
    print(f"  企业：{company_name}")
    print("=" * 60)

    module_results = {}
    for module, name in MODULE_NAMES.items():
        result = calculate_module_score(module, confirmed_items, module in assessed_modules)
        module_results[module] = result
        print(f"\n【{name}】 {result['level']}  (评分: {result['score']}/100)")
        for item in result["items"]:
            amt = f"  涉及金额约: ¥{item['amount']:,.0f}" if item["amount"] > 0 else ""
            print(f"  - [{item['code']}] {item['description']}  {item['severity']}{amt}")

    overall = calculate_overall_score(module_results)
    print("\n" + "─" * 60)
    print(f"  综合风险评分：{overall['score']}/100  {overall['level']}")
    print("─" * 60)

    # 整改优先级
    high_risk = [i for i in confirmed_items if i.severity == 3]
    if high_risk:
        print("\n⚠️  高优先级整改事项：")
        for i, item in enumerate(high_risk, 1):
            print(f"  P{i}. [{item.code}] {item.description}")

    print("\n📌 提示：本报告仅供内部自查参考，高风险事项建议咨询注册税务师。")
    print("=" * 60 + "\n")

    return {"modules": module_results, "overall": overall}


# ─────────────────────────────────────────────
# 主函数
# ─────────────────────────────────────────────

def interactive_mode():
    """交互式风险确认模式"""
    print("\n欢迎使用税务风险评分工具")
    company = input("请输入企业名称（可用代称）: ").strip() or "示例企业"

    print("\n请逐项确认以下风险是否存在（y=存在/n=不存在/s=跳过）：\n")
    confirmed = []

    for item in RISK_LIBRARY:
        module_name = MODULE_NAMES.get(item.module, item.module)
        print(f"[{item.code}] ({module_name}) {item.description}")
        ans = input("  → 是否存在？(y/n/s) ").strip().lower()
        if ans == "y":
            item.confirmed = True
            amt_str = input("  → 涉及金额（元，直接回车跳过）: ").strip()
            try:
                item.amount = float(amt_str.replace(",", "")) if amt_str else 0.0
            except ValueError:
                item.amount = 0.0
            confirmed.append(item)
        elif ans == "s":
            print("  （已跳过）")
        print()

    print_report(confirmed, company)


def json_mode(json_path: str):
    """从 JSON 文件读取已确认的风险代码"""
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    company = data.get("company", "待填写")
    confirmed_codes = set(data.get("confirmed_risks", []))
    amounts = data.get("amounts", {})
    assessed = data.get("assessed_modules", [])
    if set(assessed) - set(MODULE_NAMES):
        raise ValueError("assessed_modules 含未知模块")
    if confirmed_codes - {item.code for item in RISK_LIBRARY}:
        raise ValueError("confirmed_risks 含未知风险代码")

    confirmed = []
    for item in RISK_LIBRARY:
        if item.code in confirmed_codes:
            from dataclasses import replace
            confirmed.append(replace(item, confirmed=True, amount=amounts.get(item.code, 0.0)))

    return print_report(confirmed, company, assessed)


if __name__ == "__main__":
    # Console code pages differ across Windows installations and CI hosts.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="企业税务风险评分工具")
    parser.add_argument("--json", type=str, help="从 JSON 文件读取风险数据")
    parser.add_argument("--result-json", help="保存原生评分结果JSON")
    args = parser.parse_args()

    if args.json:
        result = json_mode(args.json)
        if args.result_json:
            from pathlib import Path
            Path(args.result_json).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        interactive_mode()
