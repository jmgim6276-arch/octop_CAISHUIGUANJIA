#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import io, sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
"""
预算差异分析脚本
用法：python budget-variance.py
或通过WorkBuddy调用，传入JSON格式的预算数据
"""

import json
import sys
from typing import Optional


def analyze_variance(budget_data: dict) -> dict:
    """
    分析预算与实际差异
    
    budget_data 格式：
    {
        "period": "2026-04",
        "items": [
            {
                "name": "营业收入",
                "budget": 1000000,
                "actual": 950000,
                "type": "revenue"  # revenue 或 cost
            },
            ...
        ]
    }
    """
    results = []
    total_budget_revenue = 0
    total_actual_revenue = 0
    total_budget_cost = 0
    total_actual_cost = 0
    
    for item in budget_data.get("items", []):
        name = item["name"]
        budget = item["budget"]
        actual = item["actual"]
        item_type = item.get("type", "cost")
        
        variance_amount = actual - budget
        variance_pct = (variance_amount / budget * 100) if budget != 0 else 0
        
        # 判断差异性质
        if item_type == "revenue":
            is_favorable = variance_amount >= 0
            total_budget_revenue += budget
            total_actual_revenue += actual
        else:
            is_favorable = variance_amount <= 0
            total_budget_cost += budget
            total_actual_cost += actual
        
        nature = "有利" if is_favorable else "不利"
        
        # 预警判断
        abs_pct = abs(variance_pct)
        if item_type == "revenue":
            warning = abs_pct >= 5 and not is_favorable
        else:
            warning = abs_pct >= 10 and not is_favorable
        
        results.append({
            "name": name,
            "budget": budget,
            "actual": actual,
            "variance_amount": variance_amount,
            "variance_pct": round(variance_pct, 2),
            "nature": nature,
            "warning": "⚠️ 需关注" if warning else "✓ 正常"
        })
    
    # 计算利润差异
    budget_profit = total_budget_revenue - total_budget_cost
    actual_profit = total_actual_revenue - total_actual_cost
    profit_variance = actual_profit - budget_profit
    profit_variance_pct = (profit_variance / budget_profit * 100) if budget_profit != 0 else 0
    
    return {
        "period": budget_data.get("period", "未指定"),
        "summary": {
            "total_budget_revenue": total_budget_revenue,
            "total_actual_revenue": total_actual_revenue,
            "revenue_variance_pct": round((total_actual_revenue - total_budget_revenue) / total_budget_revenue * 100, 2) if total_budget_revenue else 0,
            "total_budget_cost": total_budget_cost,
            "total_actual_cost": total_actual_cost,
            "budget_profit": budget_profit,
            "actual_profit": actual_profit,
            "profit_variance": profit_variance,
            "profit_variance_pct": round(profit_variance_pct, 2)
        },
        "details": results
    }


def print_report(analysis: dict):
    """打印差异分析报告"""
    print(f"\n{'='*60}")
    print(f"  预算差异分析报告  |  期间：{analysis['period']}")
    print(f"{'='*60}")
    
    summary = analysis["summary"]
    print("\n【利润汇总】")
    print(f"  预算利润：{summary['budget_profit']:>12,.0f} 元")
    print(f"  实际利润：{summary['actual_profit']:>12,.0f} 元")
    variance_sign = "+" if summary['profit_variance'] >= 0 else ""
    print(f"  利润差异：{variance_sign}{summary['profit_variance']:>12,.0f} 元  ({variance_sign}{summary['profit_variance_pct']:.1f}%)")
    
    print(f"\n{'─'*60}")
    print(f"{'项目':<12} {'预算':>10} {'实际':>10} {'差异额':>10} {'差异率':>7} {'性质':<5} {'状态'}")
    print(f"{'─'*60}")
    
    for item in analysis["details"]:
        variance_sign = "+" if item["variance_amount"] >= 0 else ""
        print(f"{item['name']:<12} {item['budget']:>10,.0f} {item['actual']:>10,.0f} "
              f"{variance_sign}{item['variance_amount']:>9,.0f} "
              f"{variance_sign}{item['variance_pct']:>5.1f}% "
              f"{item['nature']:<5} {item['warning']}")
    
    print(f"{'─'*60}\n")
    
    # 预警汇总
    warnings = [item for item in analysis["details"] if "⚠️" in item["warning"]]
    if warnings:
        print("【预警事项】")
        for w in warnings:
            print(f"  ⚠️ {w['name']}：差异率 {w['variance_pct']:.1f}%，性质{w['nature']}")
    else:
        print("【预警事项】无异常预警项目")
    print()


# 示例数据
SAMPLE_DATA = {
    "period": "2026年4月",
    "items": [
        {"name": "营业收入", "budget": 5000000, "actual": 4600000, "type": "revenue"},
        {"name": "其他收入", "budget": 200000, "actual": 210000, "type": "revenue"},
        {"name": "主营业务成本", "budget": 3500000, "actual": 3450000, "type": "cost"},
        {"name": "销售费用", "budget": 300000, "actual": 380000, "type": "cost"},
        {"name": "管理费用", "budget": 400000, "actual": 420000, "type": "cost"},
        {"name": "财务费用", "budget": 100000, "actual": 95000, "type": "cost"},
    ]
}

if __name__ == "__main__":
    # 支持从stdin读取JSON数据，或使用示例数据
    if len(sys.argv) > 1:
        try:
            with open(sys.argv[1], 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception as e:
            print(f"读取文件失败：{e}，使用示例数据")
            data = SAMPLE_DATA
    elif not sys.stdin.isatty():
        try:
            data = json.load(sys.stdin)
        except Exception as e:
            print(f"读取stdin失败：{e}，使用示例数据")
            data = SAMPLE_DATA
    else:
        print("使用示例数据...")
        data = SAMPLE_DATA
    
    result = analyze_variance(data)
    print_report(result)
