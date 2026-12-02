"""Generate an investment workbook with the native evaluator and checked formulas."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tools"))
from business_delivery import finish, new_book, output_directory, read_input


def build(data, output):
    source = output / "input.json"
    source.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    native = Path(__file__).with_name("investment-evaluation.py")
    command = [sys.executable, str(native), str(source), "--result-json", str(output / "native-investment.json")]
    run = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=30)
    if run.returncode:
        raise ValueError(run.stderr)
    result = read_input(output / "native-investment.json")
    metrics = result["metrics"]
    book = new_book("测算结果", [["指标", "数值", "口径"], ["折现率", data["wacc"], "用户输入，小数"],
        ["NPV", None, "含时点0"], ["IRR", None, "小数；非常规现金流或无可靠根留空"],
        ["非折现回收期", None, "年，按期内线性回收"], ["ROIC", metrics["roic"], "未给NOPAT/投入资本则留空"],
        ["EVA", metrics["eva"], "未给NOPAT/投入资本则留空"]])
    sheet = book.create_sheet("现金流")
    sheet.append(["期末时点", "净现金流", "累计现金流", "折现现金流", "回收时点"])
    for index, value in enumerate(data["cash_flows"], 2):
        period = index - 2
        sheet.append([period, value, f"=SUM(B$2:B{index})", f"=B{index}/(1+'测算结果'!$B$2)^A{index}",
            f'=IF(AND(C{index-1}<0,C{index}>=0),A{index}-1+ABS(C{index-1})/B{index},"")' if index > 2 else None])
    end = sheet.max_row
    book["测算结果"]["B3"] = f"=SUM('现金流'!D2:D{end})"
    if metrics["irr"] is not None:
        book["测算结果"]["B4"] = f"=IRR('现金流'!B2:B{end})"
    if metrics["payback_years"] is not None:
        book["测算结果"]["B5"] = f"=SUM('现金流'!E3:E{end})"
    book.save(output / "investment.xlsx")
    return finish(output, "kxcz-cfo", metrics, synthetic=bool(data.get("synthetic")), limitations=result["limitations"] + ["只验证给定现金流，不形成真实投资决策或市场预测"],
        scripts=[{"script": native.name, "exit_code": run.returncode}], facts=["输入全部来自本次用户数据；不存在输入失败后改用示例项目的分支。"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    build(read_input(args.input), output_directory(args.output_dir))
