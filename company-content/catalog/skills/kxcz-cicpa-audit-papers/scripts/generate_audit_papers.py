#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
中注协版审计底稿自动化生成脚本
功能：
1. 从模板目录复制全部253个底稿文件到输出目录
2. 根据客户基本信息填充所有底稿的表头信息
3. 根据财务报表数据填充各科目审定表、明细表
4. 生成完整的审计底稿文件包

用法：
  python generate_audit_papers.py --client_info client.json --financial_data financials.json --output_dir ./output

  python generate_audit_papers.py --mode copy_only --output_dir ./output
  （仅复制模板，不做数据填充，用户手动填写）
"""

import argparse
import json
import os
import shutil
import sys
import re
from pathlib import Path

try:
    import openpyxl
    from openpyxl.utils import get_column_letter
    HAS_OPENPYXL = True
except ImportError:
    HAS_OPENPYXL = False

try:
    from docx import Document
    HAS_DOCX = True
except ImportError:
    HAS_DOCX = False


# ============================================================
# 路径常量
# ============================================================
SCRIPT_DIR = Path(__file__).parent.resolve()
SKILL_DIR = SCRIPT_DIR.parent.resolve()
TEMPLATES_DIR = SKILL_DIR / "assets" / "templates"

# 审计底稿八大组成部分
AUDIT_PARTS = [
    "第一部分 初步业务活动工作底稿",
    "第二部分 风险评估与审计计划",
    "第三部分 进一步审计程序工作底稿",
    "第四部分 其他特殊事项",
    "第五部分 业务完成阶段工作底稿",
    "第六部分 集团审计的特殊考虑",
    "第七部分 IPO项目审计程序的特殊考虑",
    "第八部分 其他工具",
]


# ============================================================
# 第一步：复制模板文件到输出目录
# ============================================================
def copy_templates(output_dir: str, parts: list = None) -> str:
    """
    将模板文件复制到输出目录，保持原有目录结构。
    
    Args:
        output_dir: 输出目录路径
        parts: 要复制的部分名称列表，None表示全部复制
    
    Returns:
        实际输出目录路径
    """
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    
    if not TEMPLATES_DIR.exists():
        print(f"错误：模板目录不存在: {TEMPLATES_DIR}")
        sys.exit(1)
    
    target_parts = parts if parts else AUDIT_PARTS
    copied_count = 0
    
    for part in target_parts:
        src_part = TEMPLATES_DIR / part
        if not src_part.exists():
            print(f"警告：部分目录不存在，跳过: {part}")
            continue
        
        dst_part = output_path / part
        if dst_part.exists():
            raise FileExistsError(f"输出目录已存在，请选择新的输出路径：{dst_part}")
        shutil.copytree(src_part, dst_part)
        
        part_count = sum(len(files) for _, _, files in os.walk(dst_part))
        copied_count += part_count
        print(f"  已复制: {part} ({part_count}个文件)")
    
    print(f"\n共复制 {copied_count} 个模板文件到: {output_path}")
    from convert_legacy import convert_legacy_templates
    conversion = convert_legacy_templates(output_path)
    print(f"旧格式转换：成功{len(conversion['converted'])}份，待转换{len(conversion['pending'])}份；原文件已备份。")
    return str(output_path)


# ============================================================
# 第二步：填充客户基本信息
# ============================================================
def fill_client_info_xlsx(file_path: str, client_info: dict):
    """
    填充xlsx底稿中的客户基本信息。
    
    通常表头信息位于每个sheet的固定位置：
    - 被审计单位名称
    - 报表期间/时点
    - 编制人及日期
    - 复核人及日期
    - 索引号
    """
    if not HAS_OPENPYXL:
        print("警告：openpyxl未安装，跳过xlsx填充")
        return
    
    try:
        wb = openpyxl.load_workbook(file_path, data_only=False)
    except Exception as e:
        print(f"  跳过（无法打开）: {os.path.basename(file_path)} - {e}")
        return
    
    company = client_info.get("company_name", "")
    audit_period = client_info.get("audit_period", "")
    preparer = client_info.get("preparer", "")
    preparer_date = client_info.get("preparer_date", "")
    reviewer = client_info.get("reviewer", "")
    reviewer_date = client_info.get("reviewer_date", "")
    
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        
        # 跳过标记为"不打印"的sheet
        if "不打印" in sheet_name:
            continue
        
        # 在前20行中搜索表头信息单元格
        for row in range(1, min(21, ws.max_row + 1)):
            for col in range(1, min(11, ws.max_column + 1)):
                cell = ws.cell(row=row, column=col)
                val = str(cell.value) if cell.value else ""
                
                # 填充被审计单位
                if "被审计单位" in val and not val.replace("被审计单位", "").replace("：", "").replace(":", "").strip():
                    next_cell = ws.cell(row=row, column=col + 1)
                    if next_cell.value is None or str(next_cell.value).strip() == "":
                        next_cell.value = company
                
                # 填充报表期间/时点
                if ("时期" in val or "时点" in val or "报表期间" in val) and not val.replace("时期", "").replace("时点", "").replace("报表期间", "").replace("：", "").replace(":", "").strip():
                    next_cell = ws.cell(row=row, column=col + 1)
                    if next_cell.value is None or str(next_cell.value).strip() == "":
                        next_cell.value = audit_period
                
                # 填充编制人
                if "编制" in val and "编制人" not in val and not val.replace("编制", "").replace("：", "").replace(":", "").strip():
                    next_cell = ws.cell(row=row, column=col + 1)
                    if next_cell.value is None or str(next_cell.value).strip() == "":
                        next_cell.value = preparer
                    # 日期可能在下一行或右侧
                    date_cell = ws.cell(row=row, column=col + 2)
                    if date_cell.value is None or str(date_cell.value).strip() == "":
                        date_cell.value = preparer_date
                
                # 填充复核人
                if "复核" in val and not val.replace("复核", "").replace("：", "").replace(":", "").strip():
                    next_cell = ws.cell(row=row, column=col + 1)
                    if next_cell.value is None or str(next_cell.value).strip() == "":
                        next_cell.value = reviewer
                    date_cell = ws.cell(row=row, column=col + 2)
                    if date_cell.value is None or str(date_cell.value).strip() == "":
                        date_cell.value = reviewer_date
    
    try:
        wb.save(file_path)
        print(f"  已填充: {os.path.basename(file_path)}")
    except Exception as e:
        print(f"  保存失败: {os.path.basename(file_path)} - {e}")


def fill_client_info_docx(file_path: str, client_info: dict):
    """
    填充docx底稿中的客户基本信息。
    """
    if not HAS_DOCX:
        print("警告：python-docx未安装，跳过docx填充")
        return
    
    try:
        doc = Document(file_path)
    except Exception as e:
        print(f"  跳过（无法打开）: {os.path.basename(file_path)} - {e}")
        return
    
    company = client_info.get("company_name", "")
    audit_period = client_info.get("audit_period", "")
    preparer = client_info.get("preparer", "")
    reviewer = client_info.get("reviewer", "")
    
    # 填充表格中的信息
    for table in doc.tables:
        for row in table.rows:
            for i, cell in enumerate(row.cells):
                val = cell.text.strip()
                
                if "被审计单位" in val:
                    # 检查是否在同一单元格还是下一个单元格
                    if val == "被审计单位：" or val == "被审计单位:":
                        if i + 1 < len(row.cells):
                            target = row.cells[i + 1]
                            if not target.text.strip():
                                target.text = f" {company} "
                
                if "报表期间" in val or "时期" in val or "时点" in val:
                    if val.endswith("：") or val.endswith(":"):
                        if i + 1 < len(row.cells):
                            target = row.cells[i + 1]
                            if not target.text.strip():
                                target.text = f" {audit_period} "
                
                if "编制" in val and "复核" not in val:
                    if val == "编制：" or val == "编制:":
                        if i + 1 < len(row.cells):
                            target = row.cells[i + 1]
                            if not target.text.strip():
                                target.text = f" {preparer} "
                
                if "复核" in val:
                    if val == "复核：" or val == "复核:":
                        if i + 1 < len(row.cells):
                            target = row.cells[i + 1]
                            if not target.text.strip():
                                target.text = f" {reviewer} "
    
    try:
        doc.save(file_path)
        print(f"  已填充: {os.path.basename(file_path)}")
    except Exception as e:
        print(f"  保存失败: {os.path.basename(file_path)} - {e}")


def fill_all_client_info(output_dir: str, client_info: dict):
    """
    遍历输出目录中所有底稿文件，填充客户基本信息。
    """
    print("\n=== 开始填充客户基本信息 ===")
    
    for root, dirs, files in os.walk(output_dir):
        for f in sorted(files):
            ext = os.path.splitext(f)[1].lower()
            full_path = os.path.join(root, f)
            
            if ext == ".xlsx":
                fill_client_info_xlsx(full_path, client_info)
            elif ext == ".docx":
                fill_client_info_docx(full_path, client_info)
            elif ext in (".dox", ".xlx"):
                # WPS旧格式，跳过自动填充，提示手动处理
                pass
    
    print("\n客户基本信息填充完成。")
    print("注意：.dox 和 .xlx 格式的WPS旧文件需手动打开填写表头信息。")


# ============================================================
# 第三步：填充财务数据
# ============================================================
def fill_financial_data(output_dir: str, financial_data: dict):
    """
    根据财务报表数据填充各科目底稿。
    
    financial_data 结构示例：
    {
        "Z01": {  # 索引号
            "审定表": {
                "未审金额": 1000000,
                "调整金额": -50000,
                "审定金额": 950000
            },
            "明细表": {
                "rows": [
                    {"科目": "银行存款-工行", "金额": 500000},
                    {"科目": "银行存款-建行", "金额": 450000}
                ]
            }
        },
        ...
    }
    """
    print("\n=== 开始填充财务数据 ===")
    
    if not HAS_OPENPYXL:
        print("警告：openpyxl未安装，无法填充xlsx数据")
        return
    
    filled_count = 0
    
    for root, dirs, files in os.walk(output_dir):
        for f in sorted(files):
            if not f.endswith(".xlsx"):
                continue
            
            full_path = os.path.join(root, f)
            
            # 从文件名提取索引号
            index_num = extract_index_number(f)
            if not index_num:
                continue
            
            # 查找对应的财务数据
            data = financial_data.get(index_num)
            if not data:
                continue
            
            try:
                wb = openpyxl.load_workbook(full_path, data_only=False)
            except Exception as e:
                print(f"  跳过: {f} - {e}")
                continue
            
            modified = False
            
            # 填充审定表数据
            if "审定表" in data:
                for sheet_name in wb.sheetnames:
                    if "审定" in sheet_name:
                        ws = wb[sheet_name]
                        fill_sheet_data(ws, data["审定表"])
                        modified = True
                        break
            
            # 填充明细表数据
            if "明细表" in data:
                for sheet_name in wb.sheetnames:
                    if "明细" in sheet_name:
                        ws = wb[sheet_name]
                        fill_detail_sheet(ws, data["明细表"])
                        modified = True
                        break
            
            if modified:
                try:
                    wb.save(full_path)
                    print(f"  已填充财务数据: {f}")
                    filled_count += 1
                except Exception as e:
                    print(f"  保存失败: {f} - {e}")
    
    print(f"\n财务数据填充完成，共填充 {filled_count} 个底稿。")


def extract_index_number(filename: str) -> str:
    """
    从文件名中提取索引号。
    例如: "(Z01)货币资金.xlsx" -> "Z01"
          "(Z10-02)存货监盘.xlsx" -> "Z10-02"
          "(A)初步业务活动底稿.xlsx" -> "A"
    """
    match = re.match(r'.*?\(([A-Z][\w-]*)\)', filename)
    if match:
        return match.group(1)
    return None


def fill_sheet_data(ws, data: dict):
    """
    填充审定表中的金额数据。
    搜索包含"未审"、"调整"、"审定"等关键词的行，填充金额。
    """
    for row in range(1, ws.max_row + 1):
        for col in range(1, ws.max_column + 1):
            cell = ws.cell(row=row, column=col)
            val = str(cell.value) if cell.value else ""
            
            if "未审" in val and "金额" in val:
                if "未审金额" in data:
                    target = ws.cell(row=row, column=col + 1)
                    target.value = data["未审金额"]
            
            if "调整" in val and "金额" in val:
                if "调整金额" in data:
                    target = ws.cell(row=row, column=col + 1)
                    target.value = data["调整金额"]
            
            if "审定" in val and "金额" in val:
                if "审定金额" in data:
                    target = ws.cell(row=row, column=col + 1)
                    target.value = data["审定金额"]


def fill_detail_sheet(ws, data: dict):
    """
    填充明细表中的明细行数据。
    """
    if "rows" not in data:
        return
    
    rows = data["rows"]
    
    # 找到数据起始行（通常是表头之后的第一行）
    start_row = None
    for row in range(1, min(20, ws.max_row + 1)):
        first_cell = ws.cell(row=row, column=1)
        if first_cell.value and ("序号" in str(first_cell.value) or "项目" in str(first_cell.value) or "科目" in str(first_cell.value)):
            start_row = row + 1
            break
    
    if start_row is None:
        start_row = 5  # 默认从第5行开始
    
    for i, row_data in enumerate(rows):
        for j, (key, value) in enumerate(row_data.items()):
            ws.cell(row=start_row + i, column=j + 1, value=value)


# ============================================================
# 主函数
# ============================================================
def main():
    parser = argparse.ArgumentParser(
        description="中注协版审计底稿自动化生成脚本"
    )
    parser.add_argument(
        "--mode", 
        choices=["full", "copy_only", "fill_info", "fill_data"],
        default="full",
        help="运行模式：full=复制+填充信息+填充数据, copy_only=仅复制模板, fill_info=仅填充客户信息, fill_data=仅填充财务数据"
    )
    parser.add_argument(
        "--output_dir", 
        required=True,
        help="输出目录路径"
    )
    parser.add_argument(
        "--client_info",
        help="客户基本信息JSON文件路径"
    )
    parser.add_argument(
        "--financial_data",
        help="财务数据JSON文件路径"
    )
    parser.add_argument(
        "--parts",
        nargs="*",
        help="要处理的审计部分名称（默认全部）"
    )
    
    args = parser.parse_args()
    
    print("=" * 60)
    print("中注协版审计底稿自动化生成系统")
    print("=" * 60)
    
    # 第一步：复制模板
    if args.mode in ("full", "copy_only"):
        output_dir = copy_templates(args.output_dir, args.parts)
    else:
        output_dir = args.output_dir
    
    # 第二步：填充客户基本信息
    if args.mode in ("full", "fill_info"):
        if not args.client_info:
            print("\n错误：需要提供 --client_info 参数")
            sys.exit(1)
        
        with open(args.client_info, "r", encoding="utf-8") as f:
            client_info = json.load(f)
        
        fill_all_client_info(output_dir, client_info)
    
    # 第三步：填充财务数据
    if args.mode in ("full", "fill_data"):
        if not args.financial_data:
            print("\n错误：需要提供 --financial_data 参数")
            sys.exit(1)
        
        with open(args.financial_data, "r", encoding="utf-8") as f:
            financial_data = json.load(f)
        
        fill_financial_data(output_dir, financial_data)
    
    print("\n" + "=" * 60)
    print(f"审计底稿生成完成！")
    print(f"输出目录: {output_dir}")
    print("=" * 60)


if __name__ == "__main__":
    main()
