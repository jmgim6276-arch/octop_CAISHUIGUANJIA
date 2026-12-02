"""Produce an explicit-input net-asset rollforward alongside native audit templates."""

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment


def build(data):
    names = ("opening_restricted", "opening_unrestricted", "restricted_donations", "unrestricted_donations", "release_satisfied", "period_expenses")
    missing = [name for name in names if name not in data]
    if missing:
        raise ValueError("缺少期初或金额分项：" + ", ".join(missing))
    values = {name: data[name] for name in names}
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values.values()):
        raise ValueError("需提供两类期初明细及全部有效金额；不能以期初合计推定分类")
    book = Workbook()
    sheet = book.active
    sheet.title = "净资产变动"
    sheet.append(["项目", "金额（元）", "输入来源及口径"])
    for name in names:
        sheet.append([name, values[name], "用户输入；解除限制须经用户确认"])
    sheet.append(["期末限定净资产", "=B2+B4-B6", "期初限定＋限定捐赠－同期满足限制转出"])
    sheet.append(["期末非限定净资产", "=B3+B5+B6-B7", "期初非限定＋非限定捐赠＋解除限定－本期支出"])
    sheet.append(["期末净资产合计", "=SUM(B8:B9)", "本例无其他交易的给定假设"])
    sheet.column_dimensions["A"].width = 34
    sheet.column_dimensions["B"].width = 20
    sheet.column_dimensions["C"].width = 65
    for row in sheet:
        for cell in row:
            cell.alignment = Alignment(wrap_text=True)
        sheet.row_dimensions[row[0].row].height = 38
    return book


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    data = json.loads(Path(args.input).read_text("utf-8"))
    output = Path(args.output_dir).resolve()
    if not output.is_relative_to(Path.cwd().resolve()):
        raise ValueError("成果目录必须位于当前工作区")
    output.mkdir(parents=True, exist_ok=True)
    year = int(data["year"])
    policy = "财会〔2024〕25号及财会〔2025〕6号衔接规定" if year >= 2026 else "按历史期间核对财会〔2004〕7号及当期有效规定"
    client = output / "template-client.json"
    client.write_text(json.dumps({"audit_period": f"{year}年度", "accounting_policy": policy}, ensure_ascii=False), encoding="utf-8")
    # The original script generates Markdown framework templates, not filled Excel.
    subprocess.run([sys.executable, str(Path(__file__).with_name("generate_working_papers.py")), "--mode", "board", "--board", "E", "--client_info", str(client), "--output_dir", str(output / "original-framework")], check=True, timeout=60)
    path = output / "nonprofit.xlsx"
    build(data).save(path)
    sys.path.insert(0, str(Path.cwd() / "tools"))
    from recalculate_workbook import recalculate
    recalculate(path.relative_to(Path.cwd()).as_posix())
    sheet = load_workbook(path, data_only=True).active
    result = {"restricted_net_assets": sheet["B8"].value, "unrestricted_net_assets": sheet["B9"].value, "total_net_assets": sheet["B10"].value, "policy_reference": policy, "framework": "原脚本Markdown空白程序模板", "business_workbook": "凯旋创智新增计算表", "recalculated": True}
    (output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "analysis.md").write_text(f"# 净资产核对\n\n期末限定{result['restricted_net_assets']}元、非限定{result['unrestricted_net_assets']}元、合计{result['total_net_assets']}元。期初分项为明确输入，按给定限制同期满足并解除的假设测算。\n\n制度定位：{policy}；适用性仍需核对组织及期间。原脚本只生成空白程序框架，Excel由新增计算器生成；程序、签名及执业结论未填造。\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
