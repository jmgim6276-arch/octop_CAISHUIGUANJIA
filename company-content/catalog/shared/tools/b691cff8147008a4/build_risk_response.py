"""Build a local revenue-difference response workbook with the guarded skill engine."""

import argparse
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font


def build_book(book_revenue, declared_revenue, engine_result, cards):
    for value in (book_revenue, declared_revenue):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("收入须为已提供的有效数字")
    workbook = Workbook()
    workbook.remove(workbook.active)
    sheets = {
        "需求确认": [["事项", "已知事实／状态"], ["账面收入", book_revenue], ["申报收入", declared_revenue], ["差额原因", "待核查"], ["主体、期间、地区及纳税人身份", "待确认"], ["综合评级", engine_result["risk_label"]]],
        "风险解释": [["来源", "定位与适用范围"], ["原生风险引擎", engine_result["assessment_scope"]], ["资料状态", "未提供的画像字段保持未知；差额不等于违法或补税"], *[[name, text] for name, text in cards]],
        "核查证据": [["材料", "状态", "用途"], ["账簿、收入明细、报表", "待提供", "核对期间及收入确认口径"], ["纳税申报表与调整明细", "待提供", "核对申报与账面差异"], ["合同、发票、收款及交付凭证", "待提供", "核对交易与确认时点"], ["既有风险提示或问询原文", "待提供", "确认提示范围和回复要求"]],
        "应对步骤": [["步骤", "责任角色", "状态", "完成条件"], ["确认需求及适用期间", "企业财税负责人", "待执行", "主体、期间及范围经确认"], ["逐项核对账面与申报", "会计／税务人员", "待执行", "差异逐笔有材料支持"], ["按实际原因拟定处理建议", "财税负责人", "待执行", "复核依据、适用性及授权"], ["必要时由有权人员确认后办理", "有权办理人员", "待执行", "只执行已授权的实际动作"], ["复核、记录反馈及归档", "复核人员", "待执行", "保留真实处理证据与未完成事项"]],
        "处理反馈": [["事项", "实际处理", "证据索引", "复核人", "完成时间"], ["收入差异", None, None, None, None]],
        "计算核对": [["项目", "金额（元）", "来源／口径"], ["账面收入", book_revenue, "本次输入"], ["申报收入", declared_revenue, "本次输入"], ["账面减申报差额", None, "仅为核查线索；原因及是否违法未确认"]],
    }
    for title, rows in sheets.items():
        sheet = workbook.create_sheet(title)
        for row in rows:
            sheet.append(row)
        for row in sheet:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if cell.row == 1:
                    cell.font = Font(bold=True)
            sheet.row_dimensions[row[0].row].height = 64
        for column in sheet.columns:
            sheet.column_dimensions[column[0].column_letter].width = 42
        sheet.freeze_panes = "A2"
    workbook["计算核对"]["B4"] = "=B2-B3"
    workbook["计算核对"]["B4"].number_format = "#,##0.00"
    return workbook


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill-dir", required=True)
    parser.add_argument("--book-revenue", type=float, required=True)
    parser.add_argument("--declared-revenue", type=float, required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    workspace = Path.cwd().resolve()
    source = Path(args.skill_dir).resolve()
    output = Path(args.output_dir).resolve()
    if not source.is_relative_to(workspace) or not output.is_relative_to(workspace):
        raise ValueError("技能副本和成果必须位于当前工作区")
    if "skill-packages" in [part.lower() for part in source.parts]:
        copied = workspace / ".kxcz/skill-runtime" / source.name
        shutil.copytree(source, copied, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        source = copied
    output.mkdir(parents=True, exist_ok=True)
    profile = source / "test_profile.json"
    profile.write_text(json.dumps({"financial_data": {"book_revenue": args.book_revenue, "declared_revenue": args.declared_revenue}}), encoding="utf-8")
    result = subprocess.run([sys.executable, str(source / "scripts/risk_engine.py"), "--profile", str(profile), "--output", "json"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=True)
    (output / "engine.log").write_text(result.stdout + result.stderr, encoding="utf-8")
    engine, _ = json.JSONDecoder().raw_decode(result.stdout[result.stdout.rfind("\n{") + 1:])
    cards = []
    reference = source / "references/risk_indicators_cit.md"
    if reference.is_file():
        lines = reference.read_text("utf-8").splitlines()
        for index, line in enumerate(lines):
            if "收入" in line and ("差异" in line or "申报" in line):
                cards.append((f"risk_indicators_cit.md 第{index + 1}行", "\n".join(lines[max(0,index-1):index+3]) + "\n库内定位，适用性及依据待核实"))
    path = output / "response.xlsx"
    build_book(args.book_revenue, args.declared_revenue, engine, cards).save(path)
    sys.path.insert(0, str(workspace / "tools"))
    from recalculate_workbook import recalculate
    recalculate(path.relative_to(workspace).as_posix(), workspace=workspace)
    sheet = load_workbook(path, data_only=True)["计算核对"]
    if sheet["B4"].value != args.book_revenue - args.declared_revenue:
        raise ValueError("台账与原生计算结果不一致")
    payload = {"mode": "local", "book_revenue": args.book_revenue, "declared_revenue": args.declared_revenue, "revenue_difference": sheet["B4"].value, "risk_label": engine["risk_label"], "missing_inputs": engine["missing_inputs"], "cloud_sync": engine["cloud_sync"], "local_cards": cards, "recalculated": True, "file": path.relative_to(workspace).as_posix()}
    (output / "result.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "analysis.md").write_text(f"# 收入差异本地应对台账\n\n账面收入{args.book_revenue:g}元，申报收入{args.declared_revenue:g}元，差额{sheet['B4'].value:g}元。\n\n{engine['risk_label']}；差额原因、适用期间、税务身份及是否违法未确认。已读取本地风险模型和知识卡定位，台账公式已实际重算。核查、回复和反馈程序均为待执行；未联网、未云同步、未填写虚构签名。\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
