#!/usr/bin/env python3
"""
成本差异分析脚本
支持材料、人工、制造费用的标准成本差异分析
"""

import argparse
import json
from typing import Dict, List, Any

def material_variance(actual_price: float, standard_price: float, 
                      actual_qty: float, standard_qty: float) -> Dict:
    """材料成本差异分析"""
    price_variance = (actual_price - standard_price) * actual_qty
    quantity_variance = (actual_qty - standard_qty) * standard_price
    total_variance = price_variance + quantity_variance
    
    return {
        "差异类型": "材料成本差异",
        "价格差异": round(price_variance, 2),
        "数量差异": round(quantity_variance, 2),
        "总差异": round(total_variance, 2),
        "价格差异率": round(price_variance / (standard_price * standard_qty) * 100, 2) if standard_qty > 0 else 0,
        "数量差异率": round(quantity_variance / (standard_price * standard_qty) * 100, 2) if standard_qty > 0 else 0
    }

def labor_variance(actual_rate: float, standard_rate: float,
                   actual_hours: float, standard_hours: float) -> Dict:
    """人工成本差异分析"""
    rate_variance = (actual_rate - standard_rate) * actual_hours
    efficiency_variance = (actual_hours - standard_hours) * standard_rate
    total_variance = rate_variance + efficiency_variance
    
    return {
        "差异类型": "人工成本差异",
        "工资率差异": round(rate_variance, 2),
        "效率差异": round(efficiency_variance, 2),
        "总差异": round(total_variance, 2),
        "工资率差异率": round(rate_variance / (standard_rate * standard_hours) * 100, 2) if standard_hours > 0 else 0,
        "效率差异率": round(efficiency_variance / (standard_rate * standard_hours) * 100, 2) if standard_hours > 0 else 0
    }

def variable_overhead_variance(actual_rate: float, standard_rate: float,
                               actual_hours: float, standard_hours: float) -> Dict:
    """变动制造费用差异分析"""
    spending_variance = (actual_rate - standard_rate) * actual_hours
    efficiency_variance = (actual_hours - standard_hours) * standard_rate
    total_variance = spending_variance + efficiency_variance
    
    return {
        "差异类型": "变动制造费用差异",
        "耗费差异": round(spending_variance, 2),
        "效率差异": round(efficiency_variance, 2),
        "总差异": round(total_variance, 2)
    }

def fixed_overhead_variance(actual_cost: float, budgeted_cost: float,
                             actual_hours: float, budgeted_hours: float,
                             standard_hours: float, standard_rate: float) -> Dict:
    """固定制造费用差异分析（三因素法）"""
    spending_variance = actual_cost - budgeted_cost
    capacity_variance = (budgeted_hours - actual_hours) * standard_rate
    efficiency_variance = (actual_hours - standard_hours) * standard_rate
    total_variance = spending_variance + capacity_variance + efficiency_variance
    
    return {
        "差异类型": "固定制造费用差异",
        "耗费差异": round(spending_variance, 2),
        "产量差异(能力差异)": round(capacity_variance, 2),
        "效率差异": round(efficiency_variance, 2),
        "总差异": round(total_variance, 2)
    }

def analyze_all(data: Dict) -> List[Dict]:
    """综合差异分析"""
    results = []
    
    # 材料差异
    if "材料" in data:
        m = data["材料"]
        results.append(material_variance(
            m["实际价格"], m["标准价格"], m["实际用量"], m["标准用量"]
        ))
    
    # 人工差异
    if "人工" in data:
        l = data["人工"]
        results.append(labor_variance(
            l["实际工资率"], l["标准工资率"], l["实际工时"], l["标准工时"]
        ))
    
    # 变动制造费用差异
    if "变动制造费用" in data:
        v = data["变动制造费用"]
        results.append(variable_overhead_variance(
            v["实际分配率"], v["标准分配率"], v["实际工时"], v["标准工时"]
        ))
    
    # 固定制造费用差异
    if "固定制造费用" in data:
        f = data["固定制造费用"]
        results.append(fixed_overhead_variance(
            f["实际费用"], f["预算费用"], f["实际工时"],
            f["预算工时"], f["标准工时"], f["标准分配率"]
        ))
    
    return results

def print_report(results: List[Dict]):
    """打印差异分析报告"""
    print("\n" + "="*60)
    print("标准成本差异分析报告")
    print("="*60)
    
    total_variance = 0
    for r in results:
        print(f"\n【{r['差异类型']}】")
        print("-"*40)
        for key, value in r.items():
            if key != "差异类型":
                if "差异率" in key:
                    print(f"  {key}: {value}%")
                elif "差异" in key:
                    print(f"  {key}: {value}元")
                    if key == "总差异":
                        total_variance += value
        print()
    
    print("="*60)
    print(f"综合成本差异合计: {round(total_variance, 2)}元")
    if total_variance > 0:
        print("差异性质: 成本超支（不利差异）")
    elif total_variance < 0:
        print("差异性质: 成本节约（有利差异）")
    else:
        print("差异性质: 成本持平")
    print("="*60)

def main():
    parser = argparse.ArgumentParser(description="标准成本差异分析")
    parser.add_argument("--data", type=str, help="JSON数据文件路径")
    parser.add_argument("--interactive", action="store_true", help="交互式输入")
    
    args = parser.parse_args()
    
    if args.data:
        with open(args.data, 'r', encoding='utf-8') as f:
            data = json.load(f)
        results = analyze_all(data)
        print_report(results)
    elif args.interactive:
        print("\n=== 交互式差异分析 ===")
        data = {}
        
        # 材料输入
        print("\n材料成本数据:")
        data["材料"] = {
            "实际价格": float(input("  实际价格: ") or "0"),
            "标准价格": float(input("  标准价格: ") or "0"),
            "实际用量": float(input("  实际用量: ") or "0"),
            "标准用量": float(input("  标准用量: ") or "0")
        }
        
        # 人工输入
        print("\n人工成本数据:")
        data["人工"] = {
            "实际工资率": float(input("  实际工资率: ") or "0"),
            "标准工资率": float(input("  标准工资率: ") or "0"),
            "实际工时": float(input("  实际工时: ") or "0"),
            "标准工时": float(input("  标准工时: ") or "0")
        }
        
        results = analyze_all(data)
        print_report(results)
    else:
        # 示例数据
        example_data = {
            "材料": {
                "实际价格": 12.5, "标准价格": 10.0,
                "实际用量": 1100, "标准用量": 1000
            },
            "人工": {
                "实际工资率": 25.0, "标准工资率": 20.0,
                "实际工时": 210, "标准工时": 200
            }
        }
        print("\n使用示例数据运行分析...")
        results = analyze_all(example_data)
        print_report(results)

if __name__ == "__main__":
    main()