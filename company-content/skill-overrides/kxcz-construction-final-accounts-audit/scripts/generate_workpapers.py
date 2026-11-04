#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
基本建设工程竣工财务决算审核工作底稿 - 主控生成脚本
根据项目数据自动生成全套审核工作底稿

用法：
    python generate_workpapers.py --project-name "XX大桥" --unit-name "XX交通局" --output-dir outputs

    或通过JSON数据文件：
    python generate_workpapers.py --data-file project_data.json --output-dir outputs
"""
import sys
import os
import json
import argparse
import datetime

# 添加模块路径
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
sys.path.insert(0, os.path.join(SCRIPT_DIR, "templates"))

from utils import *
from templates.section_en_substantive import (
    generate_e_project_approval,
    generate_f_budget_execution,
    generate_g_fund_source,
    generate_h_fund_usage,
    generate_j_settlement,
    generate_l_asset_delivery,
)
from templates.section_bcdao import (
    generate_b_section,
    generate_c_section,
    generate_d_section,
    generate_a_section,
    generate_o_section,
)
from templates.section_q_other import generate_q_section


def default_project_info():
    """默认项目信息"""
    return {
        "unit_name": "",
        "project_name": "",
        "report_date": "",
        "preparer": "",
        "preparer_date": "",
        "reviewer": "",
        "reviewer_date": "",
        "firm_name": "",
        "partner": "",
    }


def validate_data(project_info, data=None):
    """数据校验"""
    errors = []
    warnings = []

    # 必填字段检查
    required_fields = ["unit_name", "project_name", "report_date"]
    for field in required_fields:
        if not project_info.get(field):
            errors.append(f"缺少必填字段：{field}")

    if errors:
        return False, errors, warnings

    # 勾稽关系预检
    if data:
        # 资金来源合计 vs 资金使用合计 + 资金结存
        source_total = 0
        usage_total = 0

        # 计算资金来源
        if "appropriations" in data:
            source_total += sum(a.get("approved_amount", 0) for a in data["appropriations"])
        if "capitals" in data:
            source_total += sum(c.get("amount", 0) for c in data["capitals"])
        if "loans" in data:
            source_total += sum(l.get("arrived_amount", 0) for l in data["loans"])

        # 计算资金使用
        if "expenditures" in data:
            exp = data["expenditures"]
            for cat_key in ["building_investment", "equipment_investment", "deferred_investment", "other_investment"]:
                if cat_key in exp:
                    for item in exp[cat_key]:
                        usage_total += item.get("book_amount", 0)

        if source_total > 0 and usage_total > 0:
            diff = abs(source_total - usage_total)
            if diff / source_total > 0.05:
                warnings.append(f"资金来源合计({source_total:.2f})与资金使用合计({usage_total:.2f})差异超过5%，请核实")

    return True, errors, warnings


def generate_all_workpapers(project_info, data=None, output_base="outputs"):
    """
    生成全套审核工作底稿

    Args:
        project_info: dict 项目基本信息
        data: dict 项目财务和审核数据
        output_base: str 输出根目录

    Returns:
        dict 生成结果，包含各区域文件路径列表
    """
    # 获取输出目录
    output_dir = get_output_dir(project_info.get("project_name", ""), output_base)
    ensure_dir(output_dir)

    results = {
        "output_dir": output_dir,
        "files": {},
        "errors": [],
        "warnings": [],
    }

    # 数据校验
    ok, errors, warnings = validate_data(project_info, data)
    results["warnings"] = warnings
    if not ok:
        results["errors"] = errors
        return results

    print("=" * 60)
    print("开始生成基本建设工程竣工财务决算审核工作底稿")
    print(f"项目名称：{project_info.get('project_name', '')}")
    print(f"被审核单位：{project_info.get('unit_name', '')}")
    print(f"输出目录：{output_dir}")
    print("=" * 60)

    # 生成顺序（按审计逻辑）
    generation_steps = [
        ("O档案信息", "O档案信息", lambda: generate_o_section(
            os.path.join(output_dir, "O档案信息"), project_info, data)),
        ("B初步业务活动", "B初步业务活动工作底稿", lambda: generate_b_section(
            os.path.join(output_dir, "B初步业务活动工作底稿"), project_info, data)),
        ("C风险评估", "C风险评估工作底稿", lambda: generate_c_section(
            os.path.join(output_dir, "C风险评估工作底稿"), project_info, data)),
        ("D内控测试", "D内控测试工作底稿", lambda: generate_d_section(
            os.path.join(output_dir, "D内控测试工作底稿"), project_info, data)),
        ("E项目批复", "E-N实质性底稿", lambda: [generate_e_project_approval(
            os.path.join(output_dir, "E-N实质性底稿", "E 项目批复情况审核.xlsx"), project_info, data)]),
        ("F概算执行", "E-N实质性底稿", lambda: [generate_f_budget_execution(
            os.path.join(output_dir, "E-N实质性底稿", "F 概算执行情况审核.xlsx"), project_info, data)]),
        ("G资金来源", "E-N实质性底稿", lambda: [generate_g_fund_source(
            os.path.join(output_dir, "E-N实质性底稿", "G 建设资金来源情况审核.xlsx"), project_info, data)]),
        ("H资金使用", "E-N实质性底稿", lambda: [generate_h_fund_usage(
            os.path.join(output_dir, "E-N实质性底稿", "H 建设资金使用情况审核.xlsx"), project_info, data)]),
        ("J建安结算", "E-N实质性底稿", lambda: [generate_j_settlement(
            os.path.join(output_dir, "E-N实质性底稿", "J 建筑安装工程结算审核.xlsx"), project_info, data)]),
        ("L资产交付", "E-N实质性底稿", lambda: [generate_l_asset_delivery(
            os.path.join(output_dir, "E-N实质性底稿", "L 资产交付使用情况审核.xlsx"), project_info, data)]),
        ("Q其他项目", "Q其他项目及问题底稿", lambda: generate_q_section(
            os.path.join(output_dir, "Q其他项目及问题底稿"), project_info, data)),
        ("A业务完成", "A业务完成阶段审核工作底稿", lambda: generate_a_section(
            os.path.join(output_dir, "A业务完成阶段审核工作底稿"), project_info, data)),
    ]

    for step_name, subdir, gen_func in generation_steps:
        print(f"\n[{step_name}] 生成中...")
        try:
            files = gen_func()
            results["files"][step_name] = files
            print(f"  ✓ 完成，生成 {len(files)} 个文件")
            for f in files:
                print(f"    - {os.path.basename(f)}")
        except Exception as e:
            print(f"  ✗ 错误：{e}")
            results["errors"].append(f"{step_name}: {str(e)}")

    # 生成目录索引
    print("\n[目录索引] 生成中...")
    index_path = os.path.join(output_dir, "00 底稿目录索引.xlsx")
    _generate_index(index_path, project_info, results)
    results["files"]["目录索引"] = [index_path]
    print(f"  ✓ 完成")

    print("\n" + "=" * 60)
    print(f"底稿生成完成！")
    print(f"输出目录：{output_dir}")
    total_files = sum(len(v) for v in results["files"].values())
    print(f"共生成 {total_files} 个文件")
    if results["warnings"]:
        print(f"警告 {len(results['warnings'])} 条：")
        for w in results["warnings"]:
            print(f"  ⚠ {w}")
    if results["errors"]:
        print(f"错误 {len(results['errors'])} 条：")
        for e in results["errors"]:
            print(f"  ✗ {e}")
    print("=" * 60)

    return results


def _generate_index(index_path, project_info, results):
    """生成目录索引Excel"""
    wb = Workbook()
    ws = wb.active
    ws.title = "底稿目录索引"
    set_column_widths(ws, {"A": 10, "B": 50, "C": 15, "D": 15, "E": 15, "F": 15, "G": 15})

    ws.merge_cells("A1:G1")
    set_cell(ws, "A1", "基本建设工程竣工财务决算审核工作底稿目录", font=title_font, align=center_align)

    set_cell(ws, "A2", f"被审核单位：{project_info.get('unit_name', '')}", font=normal_font, align=left_align)
    ws.merge_cells("A2:G2")
    set_cell(ws, "A3", f"建设项目名称：{project_info.get('project_name', '')}", font=normal_font, align=left_align)
    ws.merge_cells("A3:G3")
    set_cell(ws, "A4", f"财务报表截止日/期间：{project_info.get('report_date', '')}", font=normal_font, align=left_align)
    ws.merge_cells("A4:G4")

    header_row = 6
    set_cell(ws, f"A{header_row}", "索引号", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws, f"B{header_row}", "工作底稿名称", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws, f"C{header_row}", "文件类型", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws, f"D{header_row}", "具备", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws, f"E{header_row}", "不适用", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws, f"F{header_row}", "编制人", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws, f"G{header_row}", "复核人", font=header_font, fill=header_fill, align=center_align, border=thin_border)

    # 索引内容
    index_items = [
        ("O", "档案信息", ""),
        ("01", "封面", "docx"),
        ("05", "项目基本信息", "xlsx"),
        ("B", "初步业务活动工作底稿", ""),
        ("B3", "业务承接评价表", "xlsx"),
        ("B5", "业务风险分类判断底稿", "xlsx"),
        ("B10", "业务约定书", "docx"),
        ("B11", "资料清单", "docx"),
        ("C", "风险评估工作底稿", ""),
        ("C1", "被审核单位基本情况调查表", "xlsx"),
        ("C2", "建设项目基本情况调查表", "xlsx"),
        ("C3", "审核风险初步评价", "xlsx"),
        ("C4", "审核方案", "docx"),
        ("D", "内控测试工作底稿", ""),
        ("D", "建设项目内部控制及项目管理情况审核", "xlsx"),
        ("E", "实质性程序工作底稿", ""),
        ("E", "项目批复情况审核", "xlsx"),
        ("F", "概算执行情况审核", "xlsx"),
        ("G", "建设资金来源情况审核", "xlsx"),
        ("H", "建设资金使用情况审核", "xlsx"),
        ("J", "建筑安装工程结算审核", "xlsx"),
        ("L", "资产交付使用情况审核", "xlsx"),
        ("Q", "其他项目及问题底稿", ""),
        ("Q1-Q16", "各专项审核底稿", "docx"),
        ("A", "业务完成阶段审核工作底稿", ""),
        ("A3", "试算平衡表", "xlsx"),
        ("A6", "管理层声明书", "docx"),
        ("A7", "审核总结", "xlsx"),
    ]

    current_row = header_row + 1
    for idx, name, ftype in index_items:
        set_cell(ws, f"A{current_row}", idx, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws, f"B{current_row}", name, font=normal_font, align=left_align, border=thin_border)
        set_cell(ws, f"C{current_row}", ftype, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws, f"D{current_row}", "", font=normal_font, align=center_align, border=thin_border)
        set_cell(ws, f"E{current_row}", "", font=normal_font, align=center_align, border=thin_border)
        set_cell(ws, f"F{current_row}", project_info.get("preparer", ""), font=normal_font, align=center_align, border=thin_border)
        set_cell(ws, f"G{current_row}", project_info.get("reviewer", ""), font=normal_font, align=center_align, border=thin_border)
        current_row += 1

    setup_print_area(ws)
    save_workbook(wb, index_path)


def main():
    """命令行入口"""
    parser = argparse.ArgumentParser(description="基本建设工程竣工财务决算审核工作底稿生成工具")
    parser.add_argument("--project-name", default="", help="建设项目名称")
    parser.add_argument("--unit-name", default="", help="被审核单位名称")
    parser.add_argument("--report-date", default="", help="财务报表截止日/期间")
    parser.add_argument("--preparer", default="", help="编制人")
    parser.add_argument("--reviewer", default="", help="复核人")
    parser.add_argument("--firm-name", default="", help="事务所名称")
    parser.add_argument("--data-file", default=None, help="项目数据JSON文件路径")
    parser.add_argument("--output-dir", default="outputs", help="输出目录")

    args = parser.parse_args()

    # 构建项目信息
    project_info = default_project_info()
    project_info["project_name"] = args.project_name
    project_info["unit_name"] = args.unit_name
    project_info["report_date"] = args.report_date
    project_info["preparer"] = args.preparer
    project_info["reviewer"] = args.reviewer
    project_info["firm_name"] = args.firm_name

    # 加载数据文件
    data = None
    if args.data_file:
        with open(args.data_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        # 从数据文件中补充项目信息
        if "project_info" in data:
            for k, v in data["project_info"].items():
                if not project_info.get(k):
                    project_info[k] = v
        if "data" in data:
            data = data["data"]

    # 生成底稿
    results = generate_all_workpapers(project_info, data, args.output_dir)

    # 输出结果摘要
    print("\n生成结果摘要：")
    print(json.dumps({
        "output_dir": results["output_dir"],
        "total_sections": len(results["files"]),
        "total_files": sum(len(v) for v in results["files"].values()),
        "errors": results["errors"],
        "warnings": results["warnings"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
