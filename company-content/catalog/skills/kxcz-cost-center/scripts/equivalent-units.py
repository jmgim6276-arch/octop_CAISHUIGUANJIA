#!/usr/bin/env python3
"""
约当产量法计算脚本
用于完工产品与在产品成本分配
"""

import argparse
from typing import Dict

def equivalent_units_method(
    beginning_wip_cost: Dict,
    current_period_cost: Dict,
    completed_units: int,
    ending_wip_units: int,
    completion_rate_material: float,
    completion_rate_conversion: float
) -> Dict:
    """
    约当产量法计算
    
    参数:
    - beginning_wip_cost: 月初在产品成本 {"材料": xx, "人工": xx, "制造费用": xx}
    - current_period_cost: 本月生产费用 {"材料": xx, "人工": xx, "制造费用": xx}
    - completed_units: 完工产品数量
    - ending_wip_units: 月末在产品数量
    - completion_rate_material: 材料完工程度（一次投料为1.0，陆续投料按比例）
    - completion_rate_conversion: 工费完工程度（人工+制造费用）
    """
    
    print("\n" + "="*60)
    print("约当产量法成本分配计算")
    print("="*60)
    
    # 计算约当产量
    material_equivalent = completed_units + ending_wip_units * completion_rate_material
    conversion_equivalent = completed_units + ending_wip_units * completion_rate_conversion
    
    print("\n【约当产量计算】")
    print("-"*50)
    print(f"完工产品数量: {completed_units}")
    print(f"月末在产品数量: {ending_wip_units}")
    print(f"\n材料完工程度: {completion_rate_material*100}%")
    print(f"材料约当产量: {material_equivalent}")
    print(f"  = {completed_units} + {ending_wip_units} × {completion_rate_material}")
    
    print(f"\n工费完工程度: {completion_rate_conversion*100}%")
    print(f"工费约当产量: {conversion_equivalent}")
    print(f"  = {completed_units} + {ending_wip_units} × {completion_rate_conversion}")
    
    # 计算总费用
    total_material = beginning_wip_cost.get("材料", 0) + current_period_cost.get("材料", 0)
    total_labor = beginning_wip_cost.get("人工", 0) + current_period_cost.get("人工", 0)
    total_overhead = beginning_wip_cost.get("制造费用", 0) + current_period_cost.get("制造费用", 0)
    total_conversion = total_labor + total_overhead
    
    print("\n【总费用汇总】")
    print("-"*50)
    print(f"月初在产品成本:")
    print(f"  材料: {beginning_wip_cost.get('材料', 0)}元")
    print(f"  人工: {beginning_wip_cost.get('人工', 0)}元")
    print(f"  制造费用: {beginning_wip_cost.get('制造费用', 0)}元")
    
    print(f"\n本月生产费用:")
    print(f"  材料: {current_period_cost.get('材料', 0)}元")
    print(f"  人工: {current_period_cost.get('人工', 0)}元")
    print(f"  制造费用: {current_period_cost.get('制造费用', 0)}元")
    
    print(f"\n费用合计:")
    print(f"  材料: {total_material}元")
    print(f"  人工: {total_labor}元")
    print(f"  制造费用: {total_overhead}元")
    print(f"  工费合计: {total_conversion}元")
    
    # 计算分配率
    material_rate = total_material / material_equivalent if material_equivalent > 0 else 0
    conversion_rate = total_conversion / conversion_equivalent if conversion_equivalent > 0 else 0
    
    print("\n【费用分配率】")
    print("-"*50)
    print(f"材料分配率: {round(material_rate, 2)}元/约当产量")
    print(f"  = {total_material} ÷ {material_equivalent}")
    print(f"\n工费分配率: {round(conversion_rate, 2)}元/约当产量")
    print(f"  = {total_conversion} ÷ {conversion_equivalent}")
    
    # 分配完工产品成本
    completed_material = completed_units * material_rate
    completed_conversion = completed_units * conversion_rate
    completed_total = completed_material + completed_conversion
    
    # 分配月末在产品成本
    ending_material = ending_wip_units * completion_rate_material * material_rate
    ending_conversion = ending_wip_units * completion_rate_conversion * conversion_rate
    ending_total = ending_material + ending_conversion
    
    print("\n【完工产品成本】")
    print("-"*50)
    print(f"材料成本: {round(completed_material, 2)}元")
    print(f"  = {completed_units} × {round(material_rate, 2)}")
    print(f"人工成本: {round(completed_units * total_labor / conversion_equivalent if conversion_equivalent > 0 else 0, 2)}元")
    print(f"制造费用: {round(completed_units * total_overhead / conversion_equivalent if conversion_equivalent > 0 else 0, 2)}元")
    print(f"合计: {round(completed_total, 2)}元")
    print(f"\n单位成本: {round(completed_total / completed_units, 2)}元")
    
    print("\n【月末在产品成本】")
    print("-"*50)
    print(f"材料成本: {round(ending_material, 2)}元")
    print(f"  = {ending_wip_units} × {completion_rate_material} × {round(material_rate, 2)}")
    print(f"人工成本: {round(ending_wip_units * completion_rate_conversion * total_labor / conversion_equivalent if conversion_equivalent > 0 else 0, 2)}元")
    print(f"制造费用: {round(ending_wip_units * completion_rate_conversion * total_overhead / conversion_equivalent if conversion_equivalent > 0 else 0, 2)}元")
    print(f"合计: {round(ending_total, 2)}元")
    
    # 验证
    verification = completed_total + ending_total
    expected_total = total_material + total_conversion
    
    print("\n【成本分配验证】")
    print("-"*50)
    print(f"完工产品 + 月末在产品: {round(verification, 2)}元")
    print(f"总费用: {round(expected_total, 2)}元")
    print(f"差额: {round(verification - expected_total, 2)}元")
    if abs(verification - expected_total) < 0.01:
        print("验证结果: ✓ 分配正确")
    else:
        print("验证结果: ✗ 存在误差，请检查数据")
    
    print("="*60)
    
    return {
        "约当产量": {
            "材料": material_equivalent,
            "工费": conversion_equivalent
        },
        "分配率": {
            "材料": round(material_rate, 2),
            "工费": round(conversion_rate, 2)
        },
        "完工产品成本": {
            "材料": round(completed_material, 2),
            "人工": round(completed_units * total_labor / conversion_equivalent if conversion_equivalent > 0 else 0, 2),
            "制造费用": round(completed_units * total_overhead / conversion_equivalent if conversion_equivalent > 0 else 0, 2),
            "合计": round(completed_total, 2),
            "单位成本": round(completed_total / completed_units, 2)
        },
        "月末在产品成本": {
            "材料": round(ending_material, 2),
            "人工": round(ending_wip_units * completion_rate_conversion * total_labor / conversion_equivalent if conversion_equivalent > 0 else 0, 2),
            "制造费用": round(ending_wip_units * completion_rate_conversion * total_overhead / conversion_equivalent if conversion_equivalent > 0 else 0, 2),
            "合计": round(ending_total, 2)
        }
    }

def main():
    parser = argparse.ArgumentParser(description="约当产量法计算")
    parser.add_argument("--interactive", action="store_true", help="交互式输入")
    
    args = parser.parse_args()
    
    if args.interactive:
        print("\n=== 交互式约当产量计算 ===")
        
        print("\n月初在产品成本:")
        beginning = {
            "材料": float(input("  材料: ") or "0"),
            "人工": float(input("  人工: ") or "0"),
            "制造费用": float(input("  制造费用: ") or "0")
        }
        
        print("\n本月生产费用:")
        current = {
            "材料": float(input("  材料: ") or "0"),
            "人工": float(input("  人工: ") or "0"),
            "制造费用": float(input("  制造费用: ") or "0")
        }
        
        completed = int(input("\n完工产品数量: ") or "0")
        ending_wip = int(input("月末在产品数量: ") or "0")
        
        print("\n完工程度:")
        print("提示: 材料一次投料输入1.0，陆续投料输入投料比例")
        material_rate = float(input("  材料完工程度(0-1): ") or "1.0")
        conversion_rate = float(input("  工费完工程度(0-1): ") or "0.5")
        
        result = equivalent_units_method(
            beginning, current, completed, ending_wip,
            material_rate, conversion_rate
        )
    else:
        # 示例数据
        print("\n使用示例数据运行...")
        result = equivalent_units_method(
            beginning_wip_cost={"材料": 10000, "人工": 5000, "制造费用": 3000},
            current_period_cost={"材料": 50000, "人工": 30000, "制造费用": 20000},
            completed_units=400,
            ending_wip_units=100,
            completion_rate_material=1.0,  # 一次投料
            completion_rate_conversion=0.5  # 工费50%完工
        )

if __name__ == "__main__":
    main()