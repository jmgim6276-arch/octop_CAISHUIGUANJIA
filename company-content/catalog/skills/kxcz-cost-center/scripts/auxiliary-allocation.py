#!/usr/bin/env python3
"""
辅助生产费用交互分配法计算脚本
"""

import argparse
from typing import Dict, List

def interactive_allocation(aux_services: List[Dict]) -> Dict:
    """
    辅助生产费用交互分配法
    
    aux_services: 辅助生产车间列表
    [
        {
            "name": "供电车间",
            "total_cost": 100000,
            "total_output": 50000,
            "consumption": {"供水车间": 5000, "基本生产": 40000, "管理部门": 5000}
        },
        {
            "name": "供水车间",
            "total_cost": 80000,
            "total_output": 20000,
            "consumption": {"供电车间": 2000, "基本生产": 15000, "管理部门": 3000}
        }
    ]
    """
    
    # 第一步：交互分配（计算交互分配率）
    print("\n" + "="*60)
    print("辅助生产费用交互分配计算")
    print("="*60)
    
    # 计算各车间内部分配率
    allocation_rates = {}
    for service in aux_services:
        # 计算对外供应量（扣除对其他辅助车间的供应）
        internal_consumption = sum(
            service["consumption"].get(other["name"], 0) 
            for other in aux_services if other["name"] != service["name"]
        )
        external_output = service["total_output"] - internal_consumption
        allocation_rates[service["name"]] = {
            "内部分配率": service["total_cost"] / service["total_output"] if service["total_output"] > 0 else 0,
            "对外供应量": external_output
        }
    
    # 交互分配计算
    print("\n【第一步：交互分配】")
    print("-"*50)
    
    internal_transfers = {}
    adjusted_costs = {}
    
    for service in aux_services:
        name = service["name"]
        original_cost = service["total_cost"]
        
        # 分配出去的费用
        allocated_out = 0
        for other in aux_services:
            if other["name"] != name:
                qty = service["consumption"].get(other["name"], 0)
                amount = qty * allocation_rates[name]["内部分配率"]
                allocated_out += amount
                internal_transfers[f"{name}→{other['name']}"] = round(amount, 2)
        
        # 接受分配的费用
        allocated_in = 0
        for other in aux_services:
            if other["name"] != name:
                qty = other["consumption"].get(name, 0)
                amount = qty * allocation_rates[other["name"]]["内部分配率"]
                allocated_in += amount
                internal_transfers[f"{other['name']}→{name}"] = round(amount, 2)
        
        adjusted_costs[name] = {
            "原费用": original_cost,
            "分配出去": round(allocated_out, 2),
            "接受分配": round(allocated_in, 2),
            "对外分配费用": round(original_cost + allocated_in - allocated_out, 2)
        }
        
        print(f"\n{name}:")
        print(f"  原费用: {original_cost}元")
        print(f"  分配出去: {round(allocated_out, 2)}元")
        print(f"  接受分配: {round(allocated_in, 2)}元")
        print(f"  对外分配费用: {adjusted_costs[name]['对外分配费用']}元")
    
    # 第二步：对外分配
    print("\n【第二步：对外分配】")
    print("-"*50)
    
    final_allocation = {}
    for service in aux_services:
        name = service["name"]
        external_cost = adjusted_costs[name]["对外分配费用"]
        external_output = allocation_rates[name]["对外供应量"]
        external_rate = external_cost / external_output if external_output > 0 else 0
        
        print(f"\n{name}对外分配:")
        print(f"  对外分配费用: {external_cost}元")
        print(f"  对外供应量: {external_output}")
        print(f"  对外分配率: {round(external_rate, 4)}元/单位")
        
        # 计算各受益对象分配金额
        for beneficiary, qty in service["consumption"].items():
            if beneficiary not in [s["name"] for s in aux_services]:
                amount = qty * external_rate
                if beneficiary not in final_allocation:
                    final_allocation[beneficiary] = {}
                final_allocation[beneficiary][name] = round(amount, 2)
                print(f"  {beneficiary}: 用量{qty}, 分配金额{round(amount, 2)}元")
    
    # 汇总结果
    print("\n【对外分配汇总】")
    print("-"*50)
    summary = {}
    for beneficiary, allocations in final_allocation.items():
        total = sum(allocations.values())
        summary[beneficiary] = {
            "明细": allocations,
            "合计": round(total, 2)
        }
        print(f"\n{beneficiary}:")
        for service_name, amount in allocations.items():
            print(f"  {service_name}: {amount}元")
        print(f"  合计: {round(total, 2)}元")
    
    return {
        "内部分配": internal_transfers,
        "调整后费用": adjusted_costs,
        "对外分配": final_allocation,
        "汇总": summary
    }

def main():
    parser = argparse.ArgumentParser(description="辅助生产费用交互分配法")
    parser.add_argument("--interactive", action="store_true", help="交互式输入")
    
    args = parser.parse_args()
    
    if args.interactive:
        print("\n=== 交互式辅助生产费用分配 ===")
        
        num_services = int(input("辅助生产车间数量: ") or "2")
        aux_services = []
        
        for i in range(num_services):
            name = input(f"\n车间{i+1}名称: ") or f"车间{i+1}"
            total_cost = float(input("  总费用: ") or "0")
            total_output = float(input("  总供应量: ") or "0")
            
            consumption = {}
            print("  输入各受益对象耗用量:")
            while True:
                beneficiary = input("    受益对象名称(回车结束): ")
                if not beneficiary:
                    break
                qty = float(input(f"    {beneficiary}耗用量: ") or "0")
                consumption[beneficiary] = qty
            
            aux_services.append({
                "name": name,
                "total_cost": total_cost,
                "total_output": total_output,
                "consumption": consumption
            })
        
        result = interactive_allocation(aux_services)
    else:
        # 示例数据
        print("\n使用示例数据运行...")
        example_data = [
            {
                "name": "供电车间",
                "total_cost": 100000,
                "total_output": 50000,
                "consumption": {"供水车间": 5000, "基本生产一车间": 30000, "基本生产二车间": 10000, "管理部门": 5000}
            },
            {
                "name": "供水车间",
                "total_cost": 80000,
                "total_output": 20000,
                "consumption": {"供电车间": 2000, "基本生产一车间": 10000, "基本生产二车间": 5000, "管理部门": 3000}
            }
        ]
        result = interactive_allocation(example_data)
    
    print("\n" + "="*60)
    print("计算完成")
    print("="*60)

if __name__ == "__main__":
    main()